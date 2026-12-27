package demo.cotick;

import net.minecraft.client.Minecraft;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Unique;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** A single artificial stall in a dedicated CoTick test session. No file or network I/O. */
@Mixin(Minecraft.class)
abstract class ForwardDelay {
    @Unique private boolean cotickDemo$triggered;

    @Inject(method = "tick", at = @At("HEAD"))
    private void cotickDemo$firstForward(CallbackInfo ci) {
        if (cotickDemo$triggered || System.getProperty("cotick.session") == null) return;
        Minecraft mc = (Minecraft) (Object) this;
        if (mc.player == null || mc.getSingleplayerServer() == null || mc.gui.screen() != null) return;
        for (var mapping : mc.options.keyMappings) {
            if (!mapping.getName().equals("key.forward") || !mapping.isDown()) continue;
            cotickDemo$triggered = true;
            System.out.println("[CoTickDemo] first forward, delay_ms=" + DelayConfig.MILLIS);
            // Lab stimulus only. Never block a render thread in a real mod.
            if (DelayConfig.MILLIS > 0) {
                try { Thread.sleep(DelayConfig.MILLIS); }
                catch (InterruptedException ex) { Thread.currentThread().interrupt(); }
            }
            return;
        }
    }
}
