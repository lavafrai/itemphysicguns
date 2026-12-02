package ru.lavafrai.svogame.itemphysicguns.platform;

import net.minecraftforge.fml.loading.LoadingModList;

public final class ModDiscovery {
    private ModDiscovery() {}

    public static boolean isLoaded(String modId) {
        return LoadingModList.get().getModFileById(modId) != null;
    }
}
