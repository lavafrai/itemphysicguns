package ru.lavafrai.svogame.itemphysicguns.platform;

import com.mojang.blaze3d.pipeline.TextureTarget;

public final class ProbeTarget {
    private ProbeTarget() {}

    public static void enableStencil(TextureTarget target) {
        target.enableStencil();
    }
}
