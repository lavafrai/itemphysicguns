package ru.lavafrai.svogame.itemphysicguns.worker.mixin;

import com.mojang.text2speech.Narrator;
import net.minecraft.client.GameNarrator;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.Redirect;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(GameNarrator.class)
abstract class SilentNarratorMixin {
    // The onboarding screen checks GameNarrator.isActive() before calling the native TTS API.
    @Redirect(method = "<init>", at = @At(value = "INVOKE",
        target = "Lcom/mojang/text2speech/Narrator;getNarrator()Lcom/mojang/text2speech/Narrator;", remap = false))
    private Narrator useSilentNarrator() {
        return Narrator.EMPTY;
    }

    // An existing worker profile may have narration enabled. Suppress its native error dialog.
    @Inject(method = "checkStatus", at = @At("HEAD"), cancellable = true)
    private void skipNarratorDeviceCheck(boolean enabled, CallbackInfo callback) {
        callback.cancel();
    }
}
