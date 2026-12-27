package dev.cotick.mixin;

import com.mojang.blaze3d.platform.Window;
import dev.cotick.FocusGuard;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(Window.class)
abstract class FocusHook {
    @Inject(method="onFocus",at=@At("TAIL"))
    private void cotick$blur(long win,boolean focused,CallbackInfo ci) {
        if(!focused && win==((Window)(Object)this).handle()) FocusGuard.lost(win);
    }
}
