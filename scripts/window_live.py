"""Optional live handoff in an unmodded run. Compile a small window adapter outside mods."""
from __future__ import annotations
import os
from pathlib import Path
import subprocess
import zipfile

from runtime import clean,check

# No game classes or Fabric APIs. All callbacks execute on the GLFW thread of this test JVM.
POLICY = r'''package org.lwjgl.glfw;

import java.nio.file.*;
import com.sun.jna.Pointer;
import com.sun.jna.platform.win32.User32;
import com.sun.jna.platform.win32.WinDef.HWND;
import static org.lwjgl.glfw.GLFW.*;

final class CoTickWindow {
    private static final String id=System.getProperty("cotick.window","");
    private static final Path grant=Path.of(".cotick-user-"+id);
    private static volatile long main;
    private static int desired=GLFW_CURSOR_NORMAL,raw;
    private static boolean gotMode,gotWarp,lockApplied,rawApplied;
    private static long lastCheck;
    private static boolean approved;

    static boolean glfwInit() {
        try {
            if (!id.matches("[0-9a-f]{32}") || !Files.readString(Path.of(".cotick-plain")).equals(id)
                    || !Files.readString(Path.of("..",".cotick-plain")).equals(id))
                throw new IllegalStateException("Wrong CoTick instance");
        } catch (java.io.IOException ex) { throw new IllegalStateException(ex); }
        System.out.println("[CoTickWindow] live loaded");
        return GLFW.cotick$glfwInit();
    }

    static long nglfwCreateWindow(int width,int height,long title,long monitor,long share) {
        // Force hidden at creation. Never expose a window for even the first frame.
        glfwWindowHint(GLFW_VISIBLE,GLFW_FALSE);
        glfwWindowHint(GLFW_FOCUSED,GLFW_FALSE);
        glfwWindowHint(GLFW_FOCUS_ON_SHOW,GLFW_FALSE);
        long w=GLFW.cotick$nglfwCreateWindow(width,height,title,0L,share);
        if(main==0 && w!=0 && share==0) main=w;
        return w;
    }

    private static boolean user() {
        long now=System.nanoTime();
        if (now-lastCheck>20000000L || lastCheck==0) {
            lastCheck=now;
            approved=Files.isRegularFile(grant,LinkOption.NOFOLLOW_LINKS);
        }
        return approved;
    }

    private static boolean foreground(long w) {
        if(w==0 || w!=main || !user()) return false;
        if(glfwGetWindowAttrib(w,GLFW_VISIBLE)==0 || glfwGetWindowAttrib(w,GLFW_ICONIFIED)!=0 ||
                glfwGetWindowAttrib(w,GLFW_FOCUSED)==0) return false;
        try {
            HWND f=User32.INSTANCE.GetForegroundWindow();
            return f!=null && Pointer.nativeValue(f.getPointer())==GLFWNativeWin32.glfwGetWin32Window(w)
                    && User32.INSTANCE.IsWindowVisible(f);
        } catch (RuntimeException | LinkageError unavailable) { return false; }
    }

    private static void sync(long w) {
        if(w==0 || w!=main) return;
        boolean front=foreground(w);
        if(!front) {
            if(lockApplied) GLFW.cotick$glfwSetInputMode(w,GLFW_CURSOR,GLFW_CURSOR_NORMAL);
            if(rawApplied) GLFW.cotick$glfwSetInputMode(w,GLFW_RAW_MOUSE_MOTION,GLFW_FALSE);
            lockApplied=rawApplied=false;
            return;
        }
        if(rawApplied!=(raw!=0)) {
            GLFW.cotick$glfwSetInputMode(w,GLFW_RAW_MOUSE_MOTION,raw);
            rawApplied=raw!=0;
        }
        if(lockApplied || desired!=GLFW_CURSOR_NORMAL) {
            if(glfwGetInputMode(w,GLFW_CURSOR)!=desired)
                GLFW.cotick$glfwSetInputMode(w,GLFW_CURSOR,desired);
            lockApplied=desired!=GLFW_CURSOR_NORMAL;
        }
    }

    static void glfwSetInputMode(long w,int mode,int value) {
        if(mode!=GLFW_CURSOR && mode!=GLFW_RAW_MOUSE_MOTION) {
            GLFW.cotick$glfwSetInputMode(w,mode,value);
            return;
        }
        if(!foreground(w) && !gotMode) {
            gotMode=true;
            System.out.println("[CoTickWindow] blocked mode");
        }
        if(w!=main) return;
        if(mode==GLFW_CURSOR) desired=value; else raw=value;
        sync(w);
    }

    static void glfwSetCursorPos(long w,double x,double y) {
        if(foreground(w)) GLFW.cotick$glfwSetCursorPos(w,x,y);
        else if(!gotWarp) { gotWarp=true; System.out.println("[CoTickWindow] blocked warp"); }
    }

    static void glfwPollEvents() {
        if(lockApplied || rawApplied) sync(main);
        GLFW.cotick$glfwPollEvents();
        sync(main);
    }

    // The verified Python handoff alone can reveal a hidden run. A mod cannot steal focus on load.
    static void glfwShowWindow(long w) { if(foreground(w)) GLFW.cotick$glfwShowWindow(w); }
    static void glfwFocusWindow(long w) { if(foreground(w)) GLFW.cotick$glfwFocusWindow(w); }
    static void glfwRestoreWindow(long w) { if(foreground(w)) GLFW.cotick$glfwRestoreWindow(w); }
    static void glfwSetWindowMonitor(long w,long monitor,int x,int y,int width,int height,int rate) {
        if(foreground(w)) GLFW.cotick$glfwSetWindowMonitor(w,monitor,x,y,width,height,rate);
    }
    static void glfwDestroyWindow(long w) {
        if(w==main) {
            main=0;
            desired=GLFW_CURSOR_NORMAL;
            raw=0;
            lockApplied=rawApplied=false;
        }
        GLFW.cotick$glfwDestroyWindow(w);
    }
}
'''


def compile_policy(folder,jar,paths,jdk):
    compiler=clean(jdk/"bin/javac.exe")
    check(compiler.is_file(),"常驻交接需要匹配的完整 JDK。一次性后台 smoke 无需编译器")
    libs=[p for p in paths if p.name.startswith(("jna-","lwjgl-")) and "natives-" not in p.name]
    check(any(p.name.startswith("jna-platform-") for p in libs),"缺少本机 jna-platform，无法核实前台窗口")
    src=folder/"CoTickWindow.java"
    with src.open("x",encoding="utf8",newline="\n") as out:out.write(POLICY)
    env={k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","WINDIR","SYSTEMDRIVE","PATH","COMSPEC","PATHEXT","TEMP","TMP","PROCESSOR_ARCHITECTURE"}}
    args=[compiler,"--release","17","-proc:none","-encoding","UTF-8","-cp",os.pathsep.join(map(str,libs)),
          "-d",folder,src]
    result=subprocess.run(args,env=env,cwd=folder,stdin=subprocess.DEVNULL,capture_output=True,timeout=40,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    check(result.returncode==0,"常驻窗口保护未编译，未启动游戏。"+result.stderr.decode("utf8","replace")[:600])
    name="org/lwjgl/glfw/CoTickWindow.class"
    with zipfile.ZipFile(jar,"a") as z:
        check(name not in z.namelist(),"窗口辅助类冲突")
        z.writestr(zipfile.ZipInfo(name),clean(folder/name).read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
