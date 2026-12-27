package dev.cotick.mixin;

import com.mojang.blaze3d.platform.InputConstants;
import dev.cotick.Bridge;
import dev.cotick.FocusGuard;
import com.mojang.blaze3d.platform.Window;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(InputConstants.class)
abstract class CursorHook {
    @Inject(method="grabOrReleaseMouse", at=@At("HEAD"), cancellable=true)
    private static void cotick$cursor(Window window,int mode,double x,double y,CallbackInfo ci) {
        if (!FocusGuard.allowed(window.handle())) ci.cancel();
    }
    @Inject(method="isKeyDown",at=@At("HEAD"),cancellable=true)
    private static void cotick$physical(Window window,int code,CallbackInfoReturnable<Boolean> ci) {
        if(!Bridge.human()) ci.setReturnValue(false);
    }
}
