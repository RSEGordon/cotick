package dev.cotick;

import java.nio.file.*;
import java.util.*;
import com.google.gson.*;
import dev.cotick.mixin.ClickAccess;
import net.minecraft.client.*;

/** A tape contains a bounded list of control inputs. No commands, OS events, or target positions. */
final class Replay {
    private record Frame(List<KeyMapping> down,List<KeyMapping> clicks,double[][] mouse,boolean grab) {}
    private static final Set<String> VANILLA=Set.of("key.forward","key.back","key.left","key.right","key.jump",
        "key.sneak","key.sprint","key.use","key.attack","key.togglePerspective","key.swapOffhand",
        "key.hotbar.1","key.hotbar.2","key.hotbar.3","key.hotbar.4","key.hotbar.5","key.hotbar.6",
        "key.hotbar.7","key.hotbar.8","key.hotbar.9");
    private static List<Frame> frames;
    private static final Set<KeyMapping> pressed=new LinkedHashSet<>();
    private static final Set<KeyMapping> touched=new LinkedHashSet<>();
    private static int index;
    private static String id="";
    private static boolean pauseEnd;
    static boolean active() { return frames!=null; }
    static String action() { return id; }

    private static List<KeyMapping> keys(JsonArray list,Map<String,KeyMapping> table) {
        if (list==null || list.size()>48) throw new IllegalArgumentException("keys");
        var resolved=new ArrayList<KeyMapping>();
        for (var item:list) {
            var name=item.getAsString();
            if (!VANILLA.contains(name) && !name.matches("key\\.(mcoo_like_jagger|flymetothemcoo)\\.[a-z0-9_]+")
                && !Arrays.asList(System.getProperty("cotick.replayBinds","").split(",")).contains(name))
                throw new IllegalArgumentException("binding denied");
            if (!table.containsKey(name) || table.get(name)==null) throw new IllegalArgumentException("binding missing or ambiguous");
            resolved.add(table.get(name));
        }
        return List.copyOf(resolved);
    }

    static String start(Minecraft mc,JsonObject req) {
        if (!Bridge.ready(mc) || active() || !Bridge.action().isEmpty()) return "not-ready";
        String name=req.get("tape").getAsString();
        if(!name.matches("[a-f0-9]{32}")) return "invalid-tape";
        Path path=Journal.DIR.resolve("tapes").resolve(name+".json");
        try {
            if(!Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS) || Files.size(path)>4_194_304) return "invalid-file";
            var tape=JsonParser.parseString(Files.readString(path)).getAsJsonObject();
            if (!Journal.SESSION.equals(tape.get("session").getAsString()) || !name.equals(tape.get("id").getAsString())
                || tape.get("epoch").getAsLong()!=Bridge.epoch) return "stale-tape";
            var table=new HashMap<String,KeyMapping>();
            for(var key:mc.options.keyMappings) {
                String k=key.getName();
                table.put(k,table.containsKey(k)?null:key);
            }
            var data=tape.getAsJsonArray("frames");
            if(data.size()<1 || data.size()>3600) return "length";
            var loaded=new ArrayList<Frame>();
            for(var item:data) {
                var f=item.getAsJsonObject();
                var coords=f.getAsJsonArray("mouse");
                if (coords.size()>128) return "mouse-length";
                var mouse=new double[coords.size()][2];
                for(int i=0;i<mouse.length;i++) for(int j=0;j<2;j++) {
                    double v=coords.get(i).getAsJsonArray().get(j).getAsDouble();
                    if (!Double.isFinite(v) || Math.abs(v)>8192) return "mouse-range";
                    mouse[i][j]=v;
                }
                loaded.add(new Frame(keys(f.getAsJsonArray("down"),table),keys(f.getAsJsonArray("press"),table),
                    mouse,f.get("grab").getAsBoolean()));
            }
            pauseEnd=tape.get("holdEnd").getAsBoolean();
            index=0;
            id=req.get("id").getAsString();
            frames=loaded;
            Journal.event("replay",id+" "+name+" "+frames.size());
            return "ok";
        } catch (Exception bad) { return "invalid-tape-"+bad.getClass().getSimpleName(); }
    }

    static void step(Minecraft mc) {
        if(!active()) return;
        if (!Bridge.hidden() || !Bridge.ready(mc)) { cancel("interrupted"); return; }
        Frame frame=frames.get(index++);
        // Jagger's flight provider checks the virtual grabbed state. This never locks the real cursor.
        if (frame.grab && !mc.mouseHandler.isMouseGrabbed()) mc.mouseHandler.grabMouse();
        if (!frame.grab && mc.mouseHandler.isMouseGrabbed()) mc.mouseHandler.releaseMouse();
        for (var key:pressed) if (!frame.down.contains(key)) key.setDown(false);
        pressed.clear();
        for (var key:frame.down) {
            if (!key.isDown()) key.setDown(true);
            pressed.add(key);
            touched.add(key);
        }
        for (var key:frame.clicks) {
            var access=(ClickAccess)(Object)key;
            access.cotick$count(access.cotick$count()+1);
            touched.add(key);
        }
        for (double[] d:frame.mouse) ((Bridge.Mouse)mc.mouseHandler).cotick$look(d[0],d[1]);
    }
    static void capture(Map<String,Object> row) {
        if(active()) {
            row.put("replayIndex",index-1);
            row.put("replayLength",frames.size());
        }
    }
    static void finish(Minecraft mc) {
        if (active() && index==frames.size()) {
            cancel("completed");
            if(pauseEnd) Bridge.hold(mc,"replay-end");
        }
    }
    static void cancel(String why) {
        if(!active()) return;
        for(var key:touched) {
            key.setDown(false);
            ((ClickAccess)(Object)key).cotick$count(0);
        }
        KeyMapping.resetToggleKeys();
        touched.clear();
        pressed.clear();
        Journal.event(why,id+" "+index+" ticks");
        frames=null;
        id="";
    }
}
