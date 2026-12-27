package dev.cotick;

import com.google.gson.JsonObject;
import com.mojang.blaze3d.platform.InputConstants;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.*;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.client.input.KeyEvent;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.world.level.*;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import static org.lwjgl.glfw.GLFW.*;

public final class Bridge {
    public interface Mouse {
        void cotick$reset();
        void cotick$look(double dx, double dy);
    }
    enum Mode { AGENT, VIEW, USER }
    static Mode mode = Mode.AGENT;
    static long tick, epoch, frames;
    static double worstFrameMs;
    private static long lastFrame;
    private static boolean started, entered, stopping, grabOnce, failed, announced;
    private static long firstF9;
    private static long requestGrabUntil;
    private static final boolean HOTKEYS = !Boolean.getBoolean("cotick.noHotkeys");
    private static final boolean HOLD = !Boolean.getBoolean("cotick.continue");
    private static final boolean CAPTURES = !Boolean.getBoolean("cotick.noCaptures");
    private static volatile boolean held;
    private static boolean aligned;
    private static long lastShot;
    private static long activeAt = System.nanoTime();
    private static final long IDLE = Long.getLong("cotick.idle", 900) * 1_000_000_000L;
    private static final String SCENE = System.getProperty("cotick.scene", "flat");
    private static final String[] NAMES = {"forward","back","left","right","jump","sneak","sprint","use","attack"};
    private static Move move;
    private static int left;
    private record Move(String id, List<KeyMapping> keys, double dx, double dy, int ticks) {}

    public static boolean hidden() { return mode == Mode.AGENT; }
    public static boolean human() { return mode == Mode.USER; }
    static void blur() { grabOnce=false; firstF9=0; }
    static String action() { return move == null ? Replay.action() : move.id(); }
    public static boolean held() { return held; }
    static boolean hotkeys() { return HOTKEYS; }
    static boolean hold(Minecraft mc,String why) {
        if (mc.level==null || mc.player==null || !mc.hasSingleplayerServer() || mc.isMultiplayerServer()
            || mc.getSingleplayerServer()==null || mc.getSingleplayerServer().isPublished()) return false;
        cancel("interrupted");
        held=true;
        var e=Journal.event("hold",why);
        e.put("player",Telemetry.motion(mc.player));
        if (mc.player.isPassenger()) e.put("vehicle",Telemetry.motion(mc.player.getRootVehicle()));
        return true;
    }
    private static void resume(String why) {
        if(held) { held=false; Journal.event("resume",why); }
    }
    static boolean ready(Minecraft mc) {
        return !held && mc.player != null && mc.level != null && mc.hasSingleplayerServer()
            && mc.getSingleplayerServer()!=null && !mc.getSingleplayerServer().isPublished()
            && !mc.isMultiplayerServer() && mc.gui.screen() == null && mc.gui.overlay() == null
            && !mc.isPaused() && mc.player.isAlive();
    }

    public static void frame() {
        long now = System.nanoTime();
        if (lastFrame != 0) worstFrameMs = Math.max(worstFrameMs, (now-lastFrame)/1_000_000.0);
        lastFrame = now;
        frames++;
    }

    private static void cancel(String why) {
        Replay.cancel(why);
        if (move == null) return;
        for (var key : move.keys()) key.setDown(false);
        Journal.event(why, move.id() + " " + (move.ticks()-left) + " ticks");
        move = null;
        left = 0;
    }

    private static String title() {
        if (!HOTKEYS) return "同刻 CoTick · " + mode + " · 对话交接";
        return switch(mode) {
            case AGENT -> "同刻 CoTick · 后台调试";
            case VIEW -> "同刻 CoTick · 观察中   F10 接手   双击 F9 交回";
            case USER -> "同刻 CoTick · 你在操作   F8 标记   双击 F9 交回";
        };
    }
    private static void label(Minecraft mc) {
        String msg = title();
        mc.getWindow().setTitle(msg);
        if (!hidden() && mc.player != null) mc.gui.hud.setOverlayMessage(Component.literal(msg), false);
    }

    // Called only on the client thread. Change ownership before exposing a hidden window.
    private static void transfer(Minecraft mc, Mode next, String cause) {
        long w = mc.getWindow().handle();
        Mode old = mode;
        cancel("interrupted");
        Inputs.reset();
        epoch++;
        firstF9 = 0;
        activeAt = System.nanoTime();
        grabOnce = false;
        if (old != next) {
            mode = Mode.VIEW; // suppress every synthetic and native grab while draining old state
            KeyMapping.releaseAll();
            KeyMapping.resetToggleKeys();
            mc.mouseHandler.releaseMouse();
            ((Mouse)mc.mouseHandler).cotick$reset();
            mc.mouseHandler.setIgnoreFirstMove();
            if (glfwGetInputMode(w, GLFW_CURSOR) != GLFW_CURSOR_NORMAL)
                glfwSetInputMode(w, GLFW_CURSOR, GLFW_CURSOR_NORMAL);
            mode = next;
            FocusGuard.transfer();
            grabOnce = next == Mode.USER;
            requestGrabUntil=System.nanoTime()+2_000_000_000L;
        }
        if (next == Mode.AGENT) {
            if (HOLD && old!=Mode.AGENT && !held && !hold(mc,cause))
                Journal.event("hold-unavailable","no private world");
            if (mc.getWindow().isFullscreen()) mc.getWindow().toggleFullScreen();
            glfwHideWindow(w);
            if (glfwGetWindowAttrib(w, GLFW_VISIBLE) != 0) {
                mode = Mode.VIEW;
                Journal.event("visibility-failed","automation disabled");
            } else if (ready(mc)) mc.mouseHandler.grabMouse(); // virtual only
        } else {
            if(next==Mode.USER) resume(cause);
            if (glfwGetWindowAttrib(w, GLFW_ICONIFIED) != 0) glfwRestoreWindow(w);
            if (glfwGetWindowAttrib(w, GLFW_VISIBLE) == 0) glfwShowWindow(w);
            if (glfwGetWindowAttrib(w, GLFW_FOCUSED) == 0) glfwFocusWindow(w);
        }
        label(mc);
        var event=Journal.event("transfer", old + " -> " + mode + " (" + cause + ")");
        event.put("held",held);
        event.put("observer",Panel.online());
        if (mc.player!=null) {
            event.put("player",Telemetry.motion(mc.player));
            if(mc.player.isPassenger()) event.put("vehicle",Telemetry.motion(mc.player.getRootVehicle()));
        }
        System.out.println("[CoTick] " + old + " -> " + mode + " epoch=" + epoch + " " + cause);
    }

    public static boolean key(Minecraft mc, long window, int action, KeyEvent key) {
        if (hidden() || stopping || window != mc.getWindow().handle()) return true;
        if (!HOTKEYS) return !human();
        boolean down = action == GLFW_PRESS && glfwGetWindowAttrib(window, GLFW_FOCUSED) != 0;
        if (key.key() == GLFW_KEY_F7 && key.modifiers() == 0) {
            if (down) {
                Panel.show=!Panel.show;
                Journal.event("hud",Panel.show?"on":"off");
            }
            return true;
        }
        if (key.key() == GLFW_KEY_F8 && key.modifiers() == 0) {
            if (down) {
                mark(mc,"F8",true);
                mc.gui.hud.setOverlayMessage(Component.literal("已标记 · 第 " + tick + " 刻"), false);
            }
            return true;
        }
        if (key.key() == GLFW_KEY_F9 && key.modifiers() == 0) {
            if (down) {
                long now = System.nanoTime();
                if (firstF9 != 0 && now - firstF9 < 900_000_000L) transfer(mc, Mode.AGENT, "double-f9");
                else {
                    firstF9 = now;
                    mc.gui.hud.setOverlayMessage(Component.literal("再按一次 F9 交回 Agent"), false);
                }
            }
            return true;
        }
        if (down) firstF9 = 0;
        if (mode == Mode.VIEW && key.key() == GLFW_KEY_F10) {
            if (down) transfer(mc, Mode.USER, "f10");
            return true;
        }
        return !human();
    }

    private static String startMove(Minecraft mc, JsonObject req) {
        if (!ready(mc)) return "not-ready";
        if (move != null || Replay.active()) return "busy";
        int ticks = req.get("ticks").getAsInt();
        double dx = req.get("dx").getAsDouble(), dy = req.get("dy").getAsDouble();
        if (ticks < 1 || ticks > 200 || !Double.isFinite(dx) || !Double.isFinite(dy)
                || Math.abs(dx)>500 || Math.abs(dy)>500) return "out-of-range";
        var o = mc.options;
        var mapping = List.of(o.keyUp,o.keyDown,o.keyLeft,o.keyRight,o.keyJump,o.keyShift,o.keySprint,o.keyUse,o.keyAttack);
        var keys = new ArrayList<KeyMapping>();
        for (var name : req.getAsJsonArray("keys")) {
            int slot = Arrays.asList(NAMES).indexOf(name.getAsString());
            KeyMapping target;
            if (slot >= 0) target = mapping.get(slot);
            else {
                String binding = name.getAsString();
                if (!binding.matches("key\\.[a-zA-Z0-9_.-]+\\.[a-zA-Z0-9_.-]+")) return "unknown-key";
                var candidates = Arrays.stream(mc.options.keyMappings).filter(k -> k.getName().equals(binding)).toList();
                if (candidates.size() != 1) return "unknown-or-ambiguous-key";
                target = candidates.getFirst();
            }
            if (!keys.contains(target)) keys.add(target);
        }
        if (keys.isEmpty() && dx==0 && dy==0) return "empty";
        move = new Move(req.get("id").getAsString(), keys, dx, dy, ticks);
        left = ticks;
        Journal.event("motion",move.id()+" "+req.get("keys")+" "+ticks);
        return "ok";
    }

    private static void step(Minecraft mc) {
        if (move == null) return;
        if (!hidden() || !ready(mc)) { cancel("interrupted"); return; }
        if (!mc.mouseHandler.isMouseGrabbed()) mc.mouseHandler.grabMouse();
        for (var key : move.keys()) {
            key.setDown(true);
            if (left == move.ticks() && (key == mc.options.keyAttack || key == mc.options.keyUse))
                KeyMapping.click(InputConstants.getKey(key.saveString()));
        }
        if (move.dx()!=0 || move.dy()!=0)
            ((Mouse)mc.mouseHandler).cotick$look(move.dx(),move.dy());
        left--;
    }

    private static void mark(Minecraft mc,String note,boolean key) {
        var e=Journal.event("mark",note);
        String id=UUID.randomUUID().toString().replace("-","");
        e.put("markId",id);
        e.put("number",++Panel.markers);
        String reason=!key?"note-only":!CAPTURES?"disabled":!ready(mc)?"outside-game":
            (System.nanoTime()-lastShot<750_000_000L?"cooldown":"requested");
        if (reason.equals("requested")) {
            try { takeShot(mc,id); lastShot=System.nanoTime(); }
            catch (RuntimeException error) { reason="failed"; }
        }
        e.put("capture",reason);
    }

    private static void takeShot(Minecraft mc, String id) {
        var path = Path.of("screenshots", id+".png");
        Screenshot.takeScreenshot(mc.gameRenderer.mainRenderTarget(), image ->
            CompletableFuture.runAsync(() -> {
                try (image) {
                    Path temp = path.resolveSibling(id+".part.png");
                    image.writeToFile(temp);
                    Files.move(temp,path,StandardCopyOption.ATOMIC_MOVE);
                } catch (Exception e) { System.err.println("[CoTick] screenshot failed " + e); }
            }));
        Journal.event("screenshot", id);
    }

    private static String dispatch(Minecraft mc, JsonObject req, boolean priority) {
        String op = req.get("op").getAsString();
        long ttl = req.get("expires").getAsLong() - System.currentTimeMillis();
        if (ttl < 0 || ttl > 60000) return "expired";
        if (priority != op.equals("take")) return "wrong-slot";
        if (stopping) return "stopping";
        if (priority) { transfer(mc, Mode.USER, "take"); return "ok"; }
        if (req.get("epoch").getAsLong() != epoch) return "stale-owner";
        if (op.equals("mark")) {
            String text = req.get("note").getAsString();
            if (text.length() > 120 || text.isBlank()) return "invalid-note";
            mark(mc,text,false);
            return "ok";
        }
        if (op.equals("back")) {
            if (hidden()) return "already-agent";
            if (!req.has("released") || !req.get("released").getAsBoolean()) return "need-release";
            transfer(mc,Mode.AGENT,"released");
            return hidden() ? "ok" : "could-not-hide";
        }
        if (!hidden()) return "read-only";
        activeAt = System.nanoTime();
        switch (op) {
            case "view" -> transfer(mc,Mode.VIEW,"view");
            case "hold" -> { if (!held && !hold(mc,"requested")) return "not-private"; }
            case "resume" -> resume("requested");
            case "replay" -> { return Replay.start(mc,req); }
            case "origin" -> {
                if (!Boolean.getBoolean("cotick.retest") || !SCENE.equals("flat") || aligned || epoch!=0 ||
                    !ready(mc) || !action().isEmpty() || mc.player.isPassenger()) return "not-initial";
                var v=req.getAsJsonArray("pose");
                if(v.size()!=5) return "bad-pose";
                double[] p=new double[5];
                for(int i=0;i<5;i++) {
                    p[i]=v.get(i).getAsDouble();
                    if(!Double.isFinite(p[i]) || Math.abs(p[i])>1_000_000) return "bad-pose";
                }
                if(p[1]<-63 || p[1]>319 || Math.abs(p[4])>90) return "bad-pose";
                aligned=true;
                // Only once on a new, disposable creative flat world, before any playback.
                mc.player.connection.sendCommand(String.format(Locale.ROOT,
                    "tp @s %.6f %.6f %.6f %.6f %.6f",p[0],p[1],p[2],p[3],p[4]));
                Journal.event("origin","flat test setup").put("pose",p);
            }
            case "move" -> { return startMove(mc,req); }
            case "halt" -> cancel("interrupted");
            case "shot" -> takeShot(mc, req.get("id").getAsString());
            case "ping" -> { }
            case "vehicle" -> {
                if (!ready(mc) || move != null || Replay.active() || mc.player.isPassenger()) return "not-ready";
                if (!FabricLoader.getInstance().isModLoaded("flymetothemcoo")) return "no-flyme";
                if (!Boolean.getBoolean("flymetothemcoo.devHooks")) return "need-flyme-dev";
                String type = req.get("vehicle").getAsString();
                if (!type.matches("[a-z0-9_.-]+:[a-z0-9_./-]+")) return "invalid-vehicle";
                mc.player.connection.sendCommand("flymetothemcoo proxy def "+type);
                Journal.event("vehicle-request",type).put("player",Telemetry.motion(mc.player));
            }
            case "stop" -> close(mc, "requested");
            default -> { return "unknown-op"; }
        }
        return "ok";
    }

    private static void poll(Minecraft mc, boolean priority) {
        var req = Journal.receive(priority ? "take" : "request");
        if (req == null) return;
        try { Journal.receipt(req, dispatch(mc,req,priority)); }
        catch (RuntimeException bad) {
            cancel("interrupted");
            Journal.receipt(req, "failed-" + bad.getClass().getSimpleName());
            System.err.println("[CoTick] command rejected " + bad);
        }
    }

    private static void close(Minecraft mc, String reason) {
        if (stopping || !hidden()) return;
        stopping = true;
        cancel("interrupted");
        Journal.event("stop", reason);
        System.out.println("[CoTick] stopping " + reason);
        mc.stop();
    }

    public static void before(Minecraft mc) {
        tick++;
        if (stopping) return;
        Panel.refresh();
        FocusGuard.check(mc);
        if(held && (mc.level==null || !mc.hasSingleplayerServer())) resume("world-left");
        long w = mc.getWindow().handle();
        if (hidden() && (glfwGetWindowAttrib(w, GLFW_VISIBLE) != 0 ||
                glfwGetInputMode(w,GLFW_CURSOR) == GLFW_CURSOR_DISABLED)) {
            transfer(mc, Mode.VIEW, "unexpected-window-state");
        }
        poll(mc,true);
        poll(mc,false);
        if (stopping) return;
        if (Journal.failed != null) {
            if (!failed) {
                failed = true;
                if (!hidden()) mc.gui.hud.setOverlayMessage(Component.literal("遥测写入中断，操作权仍在你手里"),false);
            }
            if (hidden()) close(mc,"telemetry-failed");
            return;
        }
        if (hidden() && System.nanoTime() - activeAt > IDLE) { close(mc,"idle"); return; }
        if (grabOnce && System.nanoTime()>requestGrabUntil) grabOnce=false;
        if (human() && grabOnce && ready(mc) && FocusGuard.allowed(w) && mc.isWindowActive()) {
            grabOnce = false;
            mc.mouseHandler.grabMouse();
        }
        Inputs.before(mc);
        Replay.step(mc);
        step(mc);
    }

    public static void after(Minecraft mc) {
        if (!announced) {
            Journal.event("start",SCENE);
            announced = true;
        }
        if (!stopping && !started && mc.gui.screen() instanceof TitleScreen && mc.gui.overlay()==null) {
            started = true;
            if (hidden() && SCENE.equals("flat")) {
                String name = "Lab";
                mc.createWorldOpenFlows().createFreshLevel(name, new LevelSettings("同刻 CoTick", GameType.CREATIVE,
                    LevelSettings.DifficultySettings.DEFAULT,true, WorldDataConfiguration.DEFAULT),
                    new WorldOptions(26849L,false,false), regs -> regs.lookupOrThrow(Registries.WORLD_PRESET)
                    .getOrThrow(WorldPresets.FLAT).value().createWorldDimensions(), mc.gui.screen());
            } else if (hidden() && SCENE.equals("copy")) {
                mc.createWorldOpenFlows().openWorld("Lab", () -> Journal.event("open-cancelled","Lab"));
            }
        }
        if (!entered && ready(mc)) {
            entered = true;
            Journal.event("world-ready",SCENE);
            if (hidden()) mc.mouseHandler.grabMouse();
            System.out.println("[CoTick] world-ready mode=" + mode);
        }
        if (!hidden() && tick % 80 == 0) mc.getWindow().setTitle(title());
        try { Telemetry.capture(mc); }
        catch (RuntimeException bad) {
            if (!failed) { failed = true; System.err.println("[CoTick] capture failed: " + bad); }
            if (hidden()) close(mc,"capture-failed");
        }
        if (move != null && left == 0) cancel("completed");
        Replay.finish(mc);
    }
}
