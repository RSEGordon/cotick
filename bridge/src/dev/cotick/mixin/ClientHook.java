package dev.cotick.mixin;

import dev.cotick.Bridge;
import dev.cotick.FocusGuard;
import net.minecraft.client.Minecraft;
import org.lwjgl.glfw.GLFW;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.*;

@Mixin(value=Minecraft.class,priority=1500)
abstract class ClientHook {
    @Redirect(method="<init>", at=@At(value="INVOKE", target="Lorg/lwjgl/glfw/GLFW;glfwShowWindow(J)V"))
    private void cotick$startHidden(long window) {
        if (GLFW.glfwGetWindowAttrib(window, GLFW.GLFW_VISIBLE) != 0)
            throw new IllegalStateException("CoTick expected hidden GLFW context");
        System.out.println("[CoTick] GLFW_VISIBLE=0");
    }
    @Inject(method="isWindowActive", at=@At("HEAD"), cancellable=true)
    private void cotick$focus(CallbackInfoReturnable<Boolean> out) {
        if (Bridge.hidden()) out.setReturnValue(true);
    }
    @Inject(method="runTick", at=@At("HEAD"))
    private void cotick$frame(boolean render, CallbackInfo ci) {
        FocusGuard.check((Minecraft)(Object)this);
        Bridge.frame();
    }
    @Inject(method="runTick",at=@At("RETURN"))
    private void cotick$afterFrame(boolean render,CallbackInfo ci) {
        FocusGuard.check((Minecraft)(Object)this);
    }
    @Redirect(method="runTick", at=@At(value="INVOKE",target="Lnet/minecraft/client/Minecraft;tick()V"))
    private void cotick$boundary(Minecraft mc) {
        // Keep the dispatcher and the evidence loop outside other mods' HEAD and RETURN callbacks.
        // Skipping a held tick at its call site also skips END_CLIENT_TICK vehicle prediction.
        Bridge.before(mc);
        if (!Bridge.held()) mc.tick();
        Bridge.after(mc);
    }
}
