package dev.cotick.mixin;

import dev.cotick.Bridge;
import dev.cotick.Inputs;
import dev.cotick.FocusGuard;
import net.minecraft.client.Minecraft;
import net.minecraft.client.input.MouseButtonInfo;
import net.minecraft.client.MouseHandler;
import org.spongepowered.asm.mixin.*;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(MouseHandler.class)
abstract class MouseHook implements Bridge.Mouse {
    @Shadow private double accumulatedDX;
    @Shadow private double accumulatedDY;
    @Shadow private boolean isLeftPressed;
    @Shadow private boolean isMiddlePressed;
    @Shadow private boolean isRightPressed;
    @Override public void cotick$reset() {
        accumulatedDX = accumulatedDY = 0;
        isLeftPressed = isMiddlePressed = isRightPressed = false;
    }
    @Override public void cotick$look(double dx, double dy) {
        accumulatedDX += dx;
        accumulatedDY += dy;
        ((MouseHandler)(Object)this).handleAccumulatedMovement();
    }
    @Inject(method={"onButton","onScroll","onMove","onDrop"}, at=@At("HEAD"), cancellable=true)
    private void cotick$mouse(CallbackInfo ci) {
        if (!FocusGuard.mouseEvent(Minecraft.getInstance().getWindow().handle())) ci.cancel();
    }
    @Inject(method="grabMouse",at=@At("HEAD"),cancellable=true)
    private void cotick$blockGrab(CallbackInfo ci) {
        if (!Bridge.hidden() && !FocusGuard.allowed(Minecraft.getInstance().getWindow().handle())) ci.cancel();
    }
    @Inject(method="handleAccumulatedMovement",at=@At("HEAD"))
    private void cotick$delta(CallbackInfo ci) { Inputs.relative(accumulatedDX,accumulatedDY); }
    @Inject(method="onButton",at=@At("HEAD"))
    private void cotick$button(long w, MouseButtonInfo b, int action, CallbackInfo ci) {
        FocusGuard.click(w,action);
        if(FocusGuard.mouseEvent(w)) Inputs.button(b.button(),action);
    }
    @Inject(method="onScroll",at=@At("HEAD"))
    private void cotick$scroll(long w, double x, double y, CallbackInfo ci) {
        if(FocusGuard.mouseEvent(w)) Inputs.scroll(x,y);
    }
}
