package dev.cotick.mixin;

import dev.cotick.Bridge;
import net.minecraft.client.KeyboardHandler;
import net.minecraft.client.Minecraft;
import net.minecraft.client.input.KeyEvent;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(KeyboardHandler.class)
abstract class KeysHook {
    @Inject(method="keyPress", at=@At("HEAD"), cancellable=true)
    private void cotick$key(long window, int action, KeyEvent key, CallbackInfo ci) {
        if (Bridge.key(Minecraft.getInstance(), window, action, key)) ci.cancel();
    }
    @Inject(method={"charTyped", "preeditCallback"}, at=@At("HEAD"), cancellable=true)
    private void cotick$chars(CallbackInfo ci) { if (!Bridge.human()) ci.cancel(); }
}
