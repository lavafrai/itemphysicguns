package ru.lavafrai.svogame.itemphysicguns.platform;

import net.minecraftforge.client.event.ModelEvent;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.event.level.LevelEvent;
import net.minecraftforge.eventbus.api.IEventBus;
import ru.lavafrai.svogame.itemphysicguns.AutoPlacement;
import ru.lavafrai.svogame.itemphysicguns.CompatibilitySmoke;

public final class ForgeClientEvents {
    private ForgeClientEvents() {}

    public static void register(IEventBus modBus) {
        CompatibilitySmoke.enable();
        MinecraftForge.EVENT_BUS.addListener((TickEvent.ClientTickEvent event) -> {
            if (event.phase != TickEvent.Phase.END) return;
            AutoPlacement.finishPending();
            CompatibilitySmoke.tickIfEnabled();
        });
        MinecraftForge.EVENT_BUS.addListener((LevelEvent.Unload event) -> {
            if (event.getLevel().isClientSide()) AutoPlacement.clear();
        });
        modBus.addListener((ModelEvent.BakingCompleted event) -> AutoPlacement.clear());
    }
}
