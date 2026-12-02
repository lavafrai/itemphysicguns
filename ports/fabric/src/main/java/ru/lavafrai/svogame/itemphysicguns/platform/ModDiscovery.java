package ru.lavafrai.svogame.itemphysicguns.platform;

import net.fabricmc.loader.api.FabricLoader;

public final class ModDiscovery {
    private ModDiscovery() {}

    public static boolean isLoaded(String modId) {
        return FabricLoader.getInstance().isModLoaded(modId);
    }
}
