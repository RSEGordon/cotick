package dev.cotick.mixin;

import net.minecraft.client.KeyMapping;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

@Mixin(KeyMapping.class)
public interface ClickAccess {
    @Accessor("clickCount") int cotick$count();
    @Accessor("clickCount") void cotick$count(int n);
}
