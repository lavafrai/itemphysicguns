package ru.lavafrai.svogame.itemphysicguns.worker.mixin;

import net.minecraft.client.sounds.SoundEngine;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** The render worker never needs an audio device, including while resource packs reload. */
@Mixin(SoundEngine.class)
abstract class SilentWorkerMixin {
    @Inject(method="loadLibrary",at=@At("HEAD"),cancellable=true)
    private void skipAudioDevice(CallbackInfo ci) {
        com.mojang.logging.LogUtils.getLogger().info("Pose worker audio disabled");
        ci.cancel();
    }
}
