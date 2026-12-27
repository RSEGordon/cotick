package dev.cotick;

import com.sun.jna.Pointer;
import com.sun.jna.platform.win32.User32;
import com.sun.jna.platform.win32.WinDef.HWND;
import net.minecraft.client.*;
import org.lwjgl.glfw.GLFWNativeWin32;
import static org.lwjgl.glfw.GLFW.*;

/** Fail closed for cursor capture. No global ClipCursor call and no forcing other windows to lose focus. */
public final class FocusGuard {
    private static boolean releasing,wasFront,clickRequired,checkedOnce;
    private static int releases;
    private static long lastRelease;
    public static boolean systemFront(long window) {
        if (window==0) return false;
        try {
            HWND active=User32.INSTANCE.GetForegroundWindow();
            return active!=null && Pointer.nativeValue(active.getPointer())==GLFWNativeWin32.glfwGetWin32Window(window)
                && User32.INSTANCE.IsWindowVisible(active);
        } catch(RuntimeException | LinkageError unavailable) { return false; }
    }
    public static boolean front(long w) {
        return w!=0 && glfwGetWindowAttrib(w,GLFW_VISIBLE)!=0 && glfwGetWindowAttrib(w,GLFW_ICONIFIED)==0
            && glfwGetWindowAttrib(w,GLFW_FOCUSED)!=0 && systemFront(w);
    }
    public static boolean allowed(long w) { return Bridge.human() && !releasing && !clickRequired && front(w); }
    public static boolean mouseEvent(long w) { return Bridge.human() && !releasing && front(w); }
    public static boolean needsClick() { return clickRequired; }
    public static int releases() { return releases; }
    public static long lastRelease() { return lastRelease; }
    public static void click(long w,int action) {
        if (action==GLFW_PRESS && mouseEvent(w)) clickRequired=false;
    }
    public static void transfer() {
        clickRequired=false;
        wasFront=false;
        checkedOnce=false;
    }
    public static void lost(long w) {
        Minecraft mc=Minecraft.getInstance();
        if (mc==null || mc.getWindow()==null || mc.mouseHandler==null || w!=mc.getWindow().handle()) return;
        if (Bridge.human()) release(mc,w,"focus-lost");
        else normalize(w);
    }
    private static boolean normalize(long w) {
        if(glfwGetInputMode(w,GLFW_CURSOR)==GLFW_CURSOR_NORMAL) return false;
        glfwSetInputMode(w,GLFW_CURSOR,GLFW_CURSOR_NORMAL);
        return true;
    }
    private static void release(Minecraft mc,long w,String reason) {
        if (releasing) return;
        releasing=true;
        try {
            boolean changed=mc.mouseHandler.isMouseGrabbed() || wasFront;
            wasFront=false;
            clickRequired=true;
            Bridge.blur();
            // Suppress the vanilla glfwSetCursorPos warp when releasing on a different foreground HWND.
            mc.mouseHandler.releaseMouse();
            ((Bridge.Mouse)mc.mouseHandler).cotick$reset();
            mc.mouseHandler.setIgnoreFirstMove();
            KeyMapping.releaseAll();
            KeyMapping.resetToggleKeys();
            Inputs.reset();
            changed|=normalize(w);
            if (changed || !checkedOnce) {
                lastRelease=System.currentTimeMillis();
                releases++;
                Journal.event("cursor-release",reason);
            }
            checkedOnce=true;
        } finally { releasing=false; }
    }

    public static void check(Minecraft mc) {
        if(releasing || mc==null || mc.mouseHandler==null || mc.getWindow()==null) return;
        long w=mc.getWindow().handle();
        if(w==0) return;
        if(!Bridge.human()) {
            if(normalize(w)) Journal.event("cursor-release","non-user");
            return;
        }
        if (front(w)) { wasFront=true; return; }
        if(wasFront || mc.mouseHandler.isMouseGrabbed() || glfwGetInputMode(w,GLFW_CURSOR)!=GLFW_CURSOR_NORMAL)
            release(mc,w,"not-foreground");
    }
}
