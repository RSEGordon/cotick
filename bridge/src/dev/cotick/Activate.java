package dev.cotick;

import java.nio.file.*;
import java.util.*;
import net.fabricmc.loader.api.FabricLoader;
import org.objectweb.asm.tree.ClassNode;
import org.spongepowered.asm.mixin.extensibility.*;

/** With no explicit launch token this jar leaves other clients untouched. */
public final class Activate implements IMixinConfigPlugin {
    private boolean active;

    @Override public void onLoad(String pkg) {
        String token = System.getProperty("cotick.session");
        if (token == null) return;
        try {
            Path root = Path.of("").toRealPath();
            Path marker = root.resolve(".cotick");
            Path bus = root.resolve("bridge");
            if (!token.matches("[a-f0-9]{32}") ||
                !root.equals(FabricLoader.getInstance().getGameDir().toRealPath()) ||
                !Files.isRegularFile(marker, LinkOption.NOFOLLOW_LINKS) ||
                !token.equals(Files.readString(marker).strip()) ||
                !bus.equals(bus.toRealPath()) || !Files.isDirectory(bus.resolve("ack")) ||
                !Arrays.asList(FabricLoader.getInstance().getLaunchArguments(false)).contains("--disableMultiplayer"))
                throw new IllegalStateException("Wrong lab directory or multiplayer enabled");
            active = true;
        } catch (Exception error) {
            throw new IllegalStateException("Invalid 同刻 CoTick launch", error);
        }
    }
    @Override public boolean shouldApplyMixin(String target, String mixin) { return active; }
    @Override public void acceptTargets(Set<String> mine, Set<String> others) {}
    @Override public String getRefMapperConfig() { return null; }
    @Override public List<String> getMixins() { return null; }
    @Override public void preApply(String t, ClassNode c, String m, IMixinInfo i) {}
    @Override public void postApply(String t, ClassNode c, String m, IMixinInfo i) {}
}
