package dev.cotick.mixin;

import dev.cotick.Bridge;
import net.minecraft.client.gui.Gui;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(Gui.class)
abstract class PauseHook {
    @Inject(method="isPausing", at=@At("HEAD"), cancellable=true)
    private void cotick$hold(CallbackInfoReturnable<Boolean> ci) {
        if (Bridge.held()) ci.setReturnValue(true);
    }
}
