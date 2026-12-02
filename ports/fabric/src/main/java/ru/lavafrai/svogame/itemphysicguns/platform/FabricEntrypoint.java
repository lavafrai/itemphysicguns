package ru.lavafrai.svogame.itemphysicguns.platform;

import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.client.networking.v1.ClientPlayConnectionEvents;
import net.fabricmc.fabric.api.resource.ResourceManagerHelper;
import net.fabricmc.fabric.api.resource.SimpleSynchronousResourceReloadListener;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.packs.PackType;
import net.minecraft.server.packs.resources.ResourceManager;
import ru.lavafrai.svogame.itemphysicguns.AutoPlacement;
import ru.lavafrai.svogame.itemphysicguns.CompatibilitySmoke;
import ru.lavafrai.svogame.itemphysicguns.ItemPhysicGuns;

public final class FabricEntrypoint implements ClientModInitializer {
    @Override
    public void onInitializeClient() {
        ItemPhysicGuns.initialize(ModDiscovery::isLoaded);
        CompatibilitySmoke.enable();
        ClientTickEvents.END_CLIENT_TICK.register(client -> {
            AutoPlacement.finishPending();
            CompatibilitySmoke.tickIfEnabled();
        });
        ClientPlayConnectionEvents.DISCONNECT.register((handler, client) -> AutoPlacement.clear());
        ResourceManagerHelper.get(PackType.CLIENT_RESOURCES).registerReloadListener(new SimpleSynchronousResourceReloadListener() {
            @Override
            public ResourceLocation getFabricId() {
                return new ResourceLocation(ItemPhysicGuns.MODID, "placement_cache");
            }

            @Override
            public void onResourceManagerReload(ResourceManager manager) {
                AutoPlacement.clear();
            }
        });
    }
}
