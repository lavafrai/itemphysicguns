package ru.lavafrai.svogame.itemphysicguns.worker.mixin;

import net.minecraft.client.MouseHandler;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(MouseHandler.class)
abstract class HiddenMouseMixin {
    @Inject(method="grabMouse",at=@At("HEAD"),cancellable=true)
    private void keepDesktopPointer(CallbackInfo ci) { ci.cancel(); }
}
