package dev.cotick.mixin;

import dev.cotick.Panel;
import net.minecraft.client.Minecraft;
import net.minecraft.client.DeltaTracker;
import net.minecraft.client.gui.*;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(Hud.class)
abstract class HudHook {
    @Inject(method="extractRenderState", at=@At("TAIL"))
    private void cotick$draw(GuiGraphicsExtractor g, DeltaTracker dt, CallbackInfo ci) {
        if (!((Hud)(Object)this).isHidden()) Panel.draw(Minecraft.getInstance(),g);
    }
}
