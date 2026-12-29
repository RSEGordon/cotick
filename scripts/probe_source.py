"""Render a minimal, editable client-only Mixin project for a verified list of points."""
import json

RECORDER = r'''package dev.cotick.local;

import java.io.*;
import java.nio.file.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicLong;

public final class Recorder {
    private static final String[] NAMES = {__LABELS__};
    private static final ThreadLocal<long[][]> times =
        ThreadLocal.withInitial(() -> new long[NAMES.length][17]);
    private static final ArrayBlockingQueue<String> queue = new ArrayBlockingQueue<>(4096);
    private static final AtomicLong lost = new AtomicLong();
    private static volatile boolean active, closing;

    static {
        try {
            String id = System.getProperty("cotick.local", "");
            Path marker = Path.of(".cotick-plain");
            if (id.matches("[0-9a-f]{32}") && Files.readString(marker).equals(id)
                && Files.readString(Path.of("..",".cotick-plain")).equals(id)) {
                Thread writer = new Thread(Recorder::write, "CoTick-samples");
                writer.setDaemon(true);
                Runtime.getRuntime().addShutdownHook(new Thread(() -> {
                    active = false;
                    closing = true;
                    try { writer.join(1500); } catch (InterruptedException ignored) {}
                }));
                active = true;
                writer.start();
            }
        } catch (Exception ex) { active = false; }
    }

    public static void enter(int n) {
        if (!active) return;
        long[] t = times.get()[n];
        if (t[0] == 16) { t[0] = 0; lost.addAndGet(16); }
        t[(int)++t[0]] = System.nanoTime();
    }

    public static void exit(int n, double value) {
        if (!active) return;
        long end = System.nanoTime();
        long[] t = times.get()[n];
        if (t[0] == 0) { lost.incrementAndGet(); return; }
        long begin = t[(int)t[0]--];
        String row = System.currentTimeMillis()+","+begin+","+(end-begin)+","+NAMES[n]+","
            +Thread.currentThread().getId()+","+(Double.isFinite(value) ? Double.toString(value) : "");
        if (!queue.offer(row)) lost.incrementAndGet();
    }

    private static void write() {
        try (BufferedWriter out = Files.newBufferedWriter(Path.of("cotick-samples.csv"), StandardOpenOption.CREATE_NEW)) {
            out.write("seq,wall_ms,begin_ns,duration_ns,signal,thread,value,lost\n");
            int seq = 0;
            long flush = 0;
            while (!closing || !queue.isEmpty()) {
                String row = queue.poll(200,TimeUnit.MILLISECONDS);
                if (row != null) out.write((++seq)+","+row+","+lost.get()+"\n");
                if (seq >= 250000) {
                    active = false;
                    out.write("#capped,"+lost.get()+"\n");
                    return;
                }
                long now = System.nanoTime();
                if (now-flush >= 200000000L || flush == 0) { out.flush(); flush = now; }
            }
            out.write("#closed,"+lost.get()+"\n");
        } catch (Exception ex) {
            active = false;
            System.err.println("[CoTick] samples unavailable: "+ex.getClass().getSimpleName());
        }
    }
}
'''


def mixin(i, h, values):
    kind = h["desc"].split(")")[1]
    ci = "CallbackInfo" if kind=="V" else "CallbackInfoReturnable<?>"
    static = "static " if h["static"] else ""
    value = "Double.NaN"
    if h["label"] in values:
        if kind not in {"I","J","S","B","F","D","Z"}:
            raise ValueError("--value 仅适用于返回布尔或数值的方法")
        value = ("Boolean.TRUE.equals(ci.getReturnValue()) ? 1.0 : 0.0" if kind=="Z"
                 else "((Number)ci.getReturnValue()).doubleValue()")
    target = h["name"]+h["desc"]
    return f'''package dev.cotick.local.mixin;

import dev.cotick.local.Recorder;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.*;

@Mixin(targets="{h['owner']}",remap=false)
abstract class Point{i} {{
    @Inject(method="{target}",at=@At("HEAD"),require=1,remap=false)
    private {static}void cotick$begin{i}({ci} ci) {{
        Recorder.enter({i});
    }}

    @Inject(method="{target}",at=@At("RETURN"),require=1,remap=false)
    private {static}void cotick$end{i}({ci} ci) {{
        // {h["label"]}. Replace only the second argument for an approved numeric observation.
        Recorder.exit({i}, {value});
    }}
}}
'''


def files(plan):
    def encode(obj):
        return json.dumps(obj,ensure_ascii=False,indent=2)+"\n"
    def path(s):
        return "src/dev/cotick/local/"+s+".java"
    points = plan["points"]
    labels = [h["label"] for h in points]
    values = set(plan["values"])
    if not values.issubset(labels):
        raise ValueError("--value 须指定已选择的信号标签")
    depends = {"fabricloader":plan["fabric"],"minecraft":plan["minecraft"],"java":">="+str(plan["java"])}
    if plan["mod"]:
        depends[plan["mod"]["id"]] = "*"
    config = {"schemaVersion":1,"id":"cotick_local","version":"1.0.0","name":"同刻 CoTick · Local",
              "environment":"client","mixins":["cotick.local.mixins.json"],"depends":depends,
              "breaks":{"cotick":"*","mc_agent_bridge":"*"}}
    mixins = {"required":True,"minVersion":"0.8","package":"dev.cotick.local.mixin",
              "compatibilityLevel":"JAVA_"+str(min(21,plan["java"])),
              "client":["Point"+str(i) for i in range(len(points))],"injectors":{"defaultRequire":1}}
    return {"resources/fabric.mod.json":encode(config),"resources/cotick.local.mixins.json":encode(mixins),
            path("Recorder"):RECORDER.replace("__LABELS__",",".join(map(json.dumps,labels))),
            **{path(f"mixin/Point{i}"):mixin(i,h,values) for i,h in enumerate(points)}}
