package ru.lavafrai.svogame.itemphysicguns.worker.mixin;

import com.mojang.blaze3d.platform.Window;
import org.lwjgl.glfw.GLFW;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import net.minecraftforge.fml.loading.ImmediateWindowHandler;
import java.util.function.*;

@Mixin(Window.class)
abstract class HiddenWindowMixin {
    @Redirect(method="<init>", at=@At(value="INVOKE", target="Lnet/minecraftforge/fml/loading/ImmediateWindowHandler;setupMinecraftWindow(Ljava/util/function/IntSupplier;Ljava/util/function/IntSupplier;Ljava/util/function/Supplier;Ljava/util/function/LongSupplier;)J", remap=false))
    private long hideRenderSurface(IntSupplier width, IntSupplier height, Supplier<String> title, LongSupplier monitor) {
        GLFW.glfwWindowHint(GLFW.GLFW_VISIBLE, GLFW.GLFW_FALSE);
        GLFW.glfwWindowHint(GLFW.GLFW_FOCUSED, GLFW.GLFW_FALSE);
        return ImmediateWindowHandler.setupMinecraftWindow(width,height,title,monitor);
    }
}
