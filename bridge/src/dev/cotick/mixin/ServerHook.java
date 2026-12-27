package dev.cotick.mixin;

import dev.cotick.Telemetry;
import dev.cotick.Bridge;
import net.minecraft.client.Minecraft;
import net.minecraft.client.server.IntegratedServer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(IntegratedServer.class)
abstract class ServerHook {
    @Redirect(method="tickServer",at=@At(value="INVOKE",target="Lnet/minecraft/client/Minecraft;isPaused()Z"))
    private boolean cotick$pause(Minecraft mc) {
        return Bridge.held() || mc.isPaused();
    }
    @Inject(method="tickServer", at=@At("RETURN"))
    private void cotick$server(CallbackInfo ci) {
        Telemetry.server((IntegratedServer)(Object)this);
    }
}
