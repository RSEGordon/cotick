package dev.cotick;

import java.util.*;
import dev.cotick.mixin.ClickAccess;
import net.minecraft.client.*;
import org.lwjgl.glfw.*;
import org.lwjgl.system.MemoryStack;
import static org.lwjgl.glfw.GLFW.*;

/** Only play-state signals, sampled inside this client. Never stores typed characters. */
public final class Inputs {
    private static final int PAD = Integer.getInteger("cotick.pad",-1);
    private static final List<List<Number>> mouse = new ArrayList<>();
    private static final List<List<Number>> wheel = new ArrayList<>();
    private static final List<List<Number>> buttons = new ArrayList<>();
    private static boolean overflow;
    private static Map<String,Object> frame;
    private static long start=System.nanoTime();

    static void reset() {
        mouse.clear();
        wheel.clear();
        buttons.clear();
        overflow=false;
        frame=null;
        start=System.nanoTime();
    }
    private static boolean game(Minecraft mc) {
        return Bridge.human() && Bridge.ready(mc) && mc.isWindowActive()
            && glfwGetWindowAttrib(mc.getWindow().handle(), GLFW_FOCUSED)!=0;
    }
    private static void add(List<List<Number>> list,Number a,Number b) {
        if (list.size()>=128) { overflow=true; return; }
        list.add(List.of(a,b,(System.nanoTime()-start)/1000));
    }
    public static void relative(double x,double y) {
        if ((x!=0 || y!=0) && Double.isFinite(x) && Double.isFinite(y)) {
            Minecraft mc=Minecraft.getInstance();
            if (game(mc) && mc.mouseHandler.isMouseGrabbed()) add(mouse,x,y);
        }
    }
    public static void scroll(double x,double y) {
        if (Double.isFinite(x) && Double.isFinite(y) && game(Minecraft.getInstance())) add(wheel,x,y);
    }
    public static void button(int button,int action) {
        if (game(Minecraft.getInstance())) add(buttons,button,action);
    }

    // Key mappings already reflect contexts and conflicts. Read before MC consumes clicks.
    static void before(Minecraft mc) {
        if (!game(mc)) { reset(); return; }
        Map<String,Object> f=new LinkedHashMap<>();
        List<String> down=new ArrayList<>();
        Map<String,Integer> clicks=new LinkedHashMap<>();
        for (var key : mc.options.keyMappings) {
            if (key.getName().startsWith("key.debug.")) continue;
            if (key.isDown()) down.add(key.getName());
            int n=((ClickAccess)(Object)key).cotick$count();
            if (n>0) clicks.put(key.getName(),n);
        }
        f.put("down",down);
        f.put("clicks",clicks);
        f.put("mouse",List.copyOf(mouse));
        if (!buttons.isEmpty()) f.put("buttons",List.copyOf(buttons));
        if (!wheel.isEmpty()) f.put("wheel",List.copyOf(wheel));
        if (overflow) f.put("overflow",true);
        f.put("sensitivity",mc.options.sensitivity().get());
        if (PAD>=0 && PAD<=GLFW_JOYSTICK_LAST && FocusGuard.front(mc.getWindow().handle())) {
            try (MemoryStack stack=MemoryStack.stackPush()) {
                var pad=GLFWGamepadState.malloc(stack);
                if (glfwJoystickIsGamepad(PAD) && glfwGetGamepadState(PAD,pad)) {
                    var axes=new ArrayList<Float>();
                    var pressed=new ArrayList<Integer>();
                    for(int i=0;i<=GLFW_GAMEPAD_AXIS_LAST;i++) {
                        float v=pad.axes(i);
                        axes.add(Float.isFinite(v)?v:0f);
                    }
                    for(int i=0;i<=GLFW_GAMEPAD_BUTTON_LAST;i++)
                        if(pad.buttons(i)==GLFW_PRESS) pressed.add(i);
                    f.put("pad",Map.of("slot",PAD,"connected",true,"axes",axes,"pressed",pressed));
                } else f.put("pad",Map.of("slot",PAD,"connected",false));
            }
        }
        reset();
        frame=f;
    }
    static void capture(Map<String,Object> row,Minecraft mc) {
        if (frame!=null && game(mc)) row.put("input",frame);
        frame=null;
    }
}
