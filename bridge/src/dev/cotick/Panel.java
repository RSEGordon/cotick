package dev.cotick;

import java.nio.file.*;
import com.google.gson.JsonParser;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiGraphicsExtractor;

/** Compact in-game status. The heartbeat is a local reader's acknowledgement, not an LLM connection. */
public final class Panel {
    static boolean show = !Boolean.getBoolean("cotick.noHud");
    static int markers, alerts;
    static long heartbeat, lastAlert, readTick;
    static String message = "";
    static boolean online() {
        long age=System.currentTimeMillis()-heartbeat;
        return age>=-500 && age<3500 && Journal.failed==null;
    }
    static void refresh() {
        if (Bridge.tick-readTick<8) return;
        readTick=Bridge.tick;
        try {
            Path path=Journal.DIR.resolve("observer.json");
            if (!Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS) || Files.size(path)>8192) return;
            var state=JsonParser.parseString(Files.readString(path)).getAsJsonObject();
            if (!Journal.SESSION.equals(state.get("session").getAsString()) || Journal.PID!=state.get("pid").getAsLong()) return;
            heartbeat=state.get("ms").getAsLong();
            if(!state.get("running").getAsBoolean() || state.get("last_client_ms").isJsonNull() ||
                heartbeat-state.get("last_client_ms").getAsLong()>2500) heartbeat=0;
            int count=state.get("alerts").getAsInt();
            if (count>alerts) {
                lastAlert=System.currentTimeMillis();
                message=switch(state.get("lastType").getAsString()) {
                    case "rate-limit" -> "控制包限流";
                    case "server-gap" -> "服务端长刻";
                    case "telemetry-gap" -> "遥测缺口";
                    case "frame-gap" -> "长帧";
                    case "client-gap" -> "客户端长刻";
                    case "log-error" -> "日志异常";
                    case "cursor-lock" -> "检查鼠标锁定";
                    case "hold-drift" -> "检查暂停漂移";
                    default -> "检查异常记录";
                };
            }
            alerts=count;
        } catch (Exception incomplete) { /* retain the last heartbeat until it expires */ }
    }

    public static void draw(Minecraft mc, GuiGraphicsExtractor g) {
        if (!show || Bridge.hidden() || mc.player==null || mc.gui.screen()!=null || mc.gui.overlay()!=null) return;
        boolean healthy=online();
        int color=healthy ? 0xff65ebc6 : 0xffffb86b;
        String title="同刻 CoTick  ·  "+(Bridge.human()?"你在操作":"仅观察")+"  ·  "+(healthy?"遥测在线":"遥测待检查");
        String line="标记 "+markers+"    异常 "+alerts;
        String hint=FocusGuard.needsClick() && Bridge.human() ? "单击游戏继续操作" : System.currentTimeMillis()-lastAlert<4000 ? message :
            (!Bridge.hotkeys() ? "通过对话交接" : Bridge.human() ? "F8 标记    双击 F9 交回" : "F10 接手    双击 F9 交回");
        int width=Math.max(mc.font.width(title),Math.max(mc.font.width(hint),mc.font.width(line)))+15;
        int x=6,y=6;
        g.fill(x,y,x+width,y+39,0xcf101b27);
        g.fill(x,y,x+2,y+39,color);
        g.text(mc.font,title,x+8,y+5,color,false);
        g.text(mc.font,line,x+8,y+16,0xfff5f7fa,false);
        g.text(mc.font,hint,x+8,y+27,System.currentTimeMillis()-lastAlert<4000?0xffffc789:0xffbfd3e4,false);
    }
}
