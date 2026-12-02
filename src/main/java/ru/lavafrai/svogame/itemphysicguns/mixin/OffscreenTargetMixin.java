package ru.lavafrai.svogame.itemphysicguns.mixin;

import com.mojang.blaze3d.pipeline.RenderTarget;
import net.minecraft.client.Minecraft;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
import ru.lavafrai.svogame.itemphysicguns.GroundProbe;

@Mixin(Minecraft.class)
abstract class OffscreenTargetMixin {
    // Custom renderers can request or rebind Minecraft's main target while drawing an item.
    @Inject(method = "getMainRenderTarget", at = @At("HEAD"), cancellable = true)
    private void usePreviewTarget(CallbackInfoReturnable<RenderTarget> result) {
        var target = GroundProbe.currentTarget();
        if (target != null) result.setReturnValue(target);
    }
}
