package dev.cotick;

import java.util.*;
import java.lang.reflect.Method;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.Minecraft;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.phys.*;
import org.lwjgl.glfw.GLFWNativeWin32;
import static org.lwjgl.glfw.GLFW.*;

public final class Telemetry {
    private record ServerSample(IntegratedServer source, Map<String,Object> data) {}
    private static volatile ServerSample latest;
    private static long sequence, worldId, lastServerNs;
    private static java.lang.ref.WeakReference<IntegratedServer> world = new java.lang.ref.WeakReference<>(null);
    private static long previous;
    private static boolean flyChecked;
    private static Method fly;
    private static final Map<String,Method> fields = new LinkedHashMap<>();
    private static boolean jaggerChecked;
    private static final Map<String,Method> jagger = new LinkedHashMap<>();

    private static void provider(Map<String,Object> row) {
        try {
            if(!jaggerChecked) {
                jaggerChecked=true;
                if(FabricLoader.getInstance().isModLoaded("mcoo_like_jagger")) {
                    Class<?> c=Class.forName("dev.mcoo.aerobatics.AerobaticsClient");
                    for(String name:new String[]{"enabled","flying","driving","spaceshipPiloting","fixedPitchCamera"}) {
                        try { jagger.put(name,c.getMethod(name)); }
                        catch(NoSuchMethodException unavailable) { /* older compatible builds */ }
                    }
                }
            }
            if(jagger.isEmpty()) return;
            var data=new LinkedHashMap<String,Object>();
            for(var f:jagger.entrySet()) data.put(f.getKey(),f.getValue().invoke(null));
            row.put("jagger",data);
        } catch(ReflectiveOperationException | RuntimeException | LinkageError unavailable) {
            jagger.clear();
            Journal.event("optional-api-unavailable","Jagger "+unavailable.getClass().getSimpleName());
        }
    }

    static Map<String,Object> motion(Entity e) {
        var row = new LinkedHashMap<String,Object>();
        var v = e.getDeltaMovement();
        row.put("type", BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).toString());
        row.put("entity", e.getId());
        row.put("pos", List.of(e.getX(), e.getY(), e.getZ()));
        row.put("vel", List.of(v.x, v.y, v.z));
        row.put("yaw", e.getYRot());
        row.put("pitch", e.getXRot());
        row.put("ground", e.onGround());
        return row;
    }

    // Snapshot only on the integrated server thread. Never read mutable server entities from the render thread.
    public static void server(IntegratedServer s) {
        if (s.isPublished() || s.getPlayerList() == null || s.getPlayerList().getPlayers().size() != 1) {
            latest = null;
            return;
        }
        var p = s.getPlayerList().getPlayers().getFirst();
        if (world.get()!=s) {
            world = new java.lang.ref.WeakReference<>(s);
            worldId++;
            lastServerNs=0;
        }
        var row = Journal.identity();
        long now = (long)row.get("monoNs");
        row.put("world",worldId);
        row.put("seq",++sequence);
        row.put("paused",s.isPaused());
        if (lastServerNs!=0) row.put("dtMs",(now-lastServerNs)/1_000_000.0);
        lastServerNs=now;
        row.put("tick", s.getTickCount());
        row.put("game", p.level().getGameTime());
        row.put("dim", p.level().dimension().identifier().toString());
        row.put("player", motion(p));
        if (p.isPassenger()) row.put("vehicle", motion(p.getRootVehicle()));
        Journal.server(row);
        var snapshot = new LinkedHashMap<>(row);
        snapshot.remove("session");
        snapshot.remove("pid");
        latest = new ServerSample(s, snapshot);
    }

    // Use the public API only when the optional local vehicle mod exposes it.
    private static void attitude(Map<String,Object> row) {
        try {
            if (!flyChecked) {
                flyChecked = true;
                if (FabricLoader.getInstance().isModLoaded("flymetothemcoo"))
                    fly = Class.forName("dev.flymetothemcoo.api.FlyMeApi").getMethod("currentVehicleAttitude");
            }
            if (fly == null) return;
            Object pose = ((Optional<?>)fly.invoke(null)).orElse(null);
            if (pose == null) return;
            if (fields.isEmpty()) {
                for (String name : new String[]{"yaw","pitch","roll","velocityX","velocityY","velocityZ","onGround"})
                    fields.put(name, pose.getClass().getMethod(name));
            }
            var values = new LinkedHashMap<String,Object>();
            for (var f : fields.entrySet()) values.put(f.getKey(), f.getValue().invoke(pose));
            row.put("flyme", values);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            fly = null;
            Journal.event("optional-api-unavailable", error.getClass().getSimpleName());
        }
    }

    static void capture(Minecraft mc) {
        var row = Journal.base();
        long now = System.nanoTime();
        if (previous != 0) row.put("dtMs", (now-previous)/1_000_000.0);
        previous = now;
        long w = mc.getWindow().handle();
        row.put("hwnd", GLFWNativeWin32.glfwGetWin32Window(w));
        row.put("visible", glfwGetWindowAttrib(w, GLFW_VISIBLE) != 0);
        row.put("focused", glfwGetWindowAttrib(w, GLFW_FOCUSED) != 0);
        row.put("iconified", glfwGetWindowAttrib(w, GLFW_ICONIFIED) != 0);
        row.put("virtual", Bridge.hidden());
        row.put("grabbed", mc.mouseHandler.isMouseGrabbed());
        row.put("cursorLocked", glfwGetInputMode(w, GLFW_CURSOR) != GLFW_CURSOR_NORMAL);
        row.put("osForeground", FocusGuard.systemFront(w));
        row.put("captureAllowed",FocusGuard.allowed(w));
        row.put("clickRequired",FocusGuard.needsClick());
        row.put("releaseCount",FocusGuard.releases());
        row.put("lastReleaseMs",FocusGuard.lastRelease());
        row.put("fps", mc.getFps());
        row.put("frames", Bridge.frames);
        row.put("maxFrameMs", Bridge.worstFrameMs);
        Bridge.worstFrameMs = 0;
        row.put("paused", mc.isPaused());
        row.put("held", Bridge.held());
        row.put("observer", Panel.online());
        row.put("markers", Panel.markers);
        row.put("alerts", Panel.alerts);
        row.put("hud", Panel.show);
        Inputs.capture(row,mc);
        Replay.capture(row);
        row.put("screen", mc.gui.screen() == null ? "" : mc.gui.screen().getClass().getSimpleName());
        row.put("overlay", mc.gui.overlay() == null ? "" : mc.gui.overlay().getClass().getSimpleName());
        row.put("ready", Bridge.ready(mc));
        row.put("action", Bridge.action());
        var p = mc.player;
        if (p != null && mc.level != null && mc.hasSingleplayerServer() && !mc.isMultiplayerServer()) {
            row.put("game", mc.level.getGameTime());
            row.put("dim", mc.level.dimension().identifier().toString());
            row.put("player", motion(p));
            row.put("item", BuiltInRegistries.ITEM.getKey(p.getMainHandItem().getItem()).toString());
            if (p.isPassenger()) row.put("vehicle", motion(p.getRootVehicle()));
            var keys = new ArrayList<String>();
            if (mc.gui.screen()==null && mc.gui.overlay()==null)
                for (var key : mc.options.keyMappings) if (key.isDown()) keys.add(key.getName());
            row.put("keys", keys);
            var input = p.input.keyPresses;
            var movement = new ArrayList<String>();
            if (input.forward()) movement.add("forward");
            if (input.backward()) movement.add("back");
            if (input.left()) movement.add("left");
            if (input.right()) movement.add("right");
            if (input.jump()) movement.add("jump");
            if (input.shift()) movement.add("sneak");
            if (input.sprint()) movement.add("sprint");
            row.put("movement", movement);
            if (mc.hitResult instanceof BlockHitResult b && b.getType()==HitResult.Type.BLOCK) {
                var pos = b.getBlockPos();
                row.put("hit", Map.of("at", List.of(pos.getX(),pos.getY(),pos.getZ()),
                    "block", mc.level.getBlockState(pos).toString()));
            } else if (mc.hitResult instanceof EntityHitResult e) {
                row.put("hit", Map.of("entity", e.getEntity().getId()));
            }
            var server = latest;
            if (server != null && server.source() == mc.getSingleplayerServer()) row.put("server", server.data());
            attitude(row);
            if(mc.player.isPassenger()) provider(row);
        }
        Journal.enqueue(row);
    }
}
