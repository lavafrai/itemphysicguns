package ru.lavafrai.svogame.itemphysicguns;

import com.mojang.logging.LogUtils;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.AccessibilityOnboardingScreen;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.world.Difficulty;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.item.CreativeModeTabs;
import net.minecraft.world.level.GameRules;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.LevelSettings;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.phys.Vec3;

import java.util.UUID;

/** Enabled only by the compatibility runner in its temporary game directory. */
public final class CompatibilitySmoke {
    private static CompatibilitySmoke active;

    private final String namespace;
    private final String runId;
    private final String lootTable;
    private final UUID dropId = UUID.randomUUID();
    private boolean opening;
    private boolean spawned;
    private int ticksAfterRender;

    private CompatibilitySmoke(String namespace, String runId) {
        this.namespace = namespace;
        this.runId = runId;
        this.lootTable = System.getProperty("itemphysicguns.smoke.loot");
    }

    public static void enable() {
        String namespace = System.getProperty("itemphysicguns.smoke.mod");
        String runId = System.getProperty("itemphysicguns.smoke.id");
        if (namespace == null || runId == null) return;
        active = new CompatibilitySmoke(namespace, runId);
    }

    public static void tickIfEnabled() {
        if (active != null) active.tick();
    }

    public static void rendered(ItemEntity entity) {
        if (active != null && active.spawned && active.ticksAfterRender == 0 &&
                (active.dropId.equals(entity.getUUID()) ||
                        active.lootTable != null && entity.getItem().getTag() != null &&
                                entity.getItem().getTag().contains("gz_data"))) {
            active.ticksAfterRender = 1;
        }
    }

    private void tick() {
        Minecraft game = Minecraft.getInstance();
        if (!opening && game.getOverlay() == null &&
                (game.screen instanceof TitleScreen || game.screen instanceof AccessibilityOnboardingScreen)) {
            openWorld(game);
            return;
        }
        if (game.level == null || game.player == null || game.getSingleplayerServer() == null) return;
        if (!spawned && game.player.tickCount > 20) {
            spawnDrop(game);
        }
        if (ticksAfterRender > 0 && ++ticksAfterRender == 40) {
            LogUtils.getLogger().info("IPG_COMPAT_PASS {}", runId);
            game.stop();
        }
    }

    private void openWorld(Minecraft game) {
        opening = true;
        game.options.pauseOnLostFocus = false;
        game.options.framerateLimit().set(30);
        game.options.renderDistance().set(3);
        game.options.simulationDistance().set(5);
        String world = "IPG-Compatibility-" + runId;
        var settings = new LevelSettings(world, GameType.CREATIVE, false, Difficulty.PEACEFUL,
                false, new GameRules(), WorldDataConfiguration.DEFAULT);
        game.createWorldOpenFlows().createFreshLevel(world, settings, new WorldOptions(1, false, false),
                access -> access.registryOrThrow(Registries.WORLD_PRESET)
                        .getHolderOrThrow(WorldPresets.FLAT).value().createWorldDimensions());
    }

    private void spawnDrop(Minecraft game) {
        var player = game.player;
        var server = game.getSingleplayerServer();
        Vec3 position = player.position().add(Vec3.directionFromRotation(0, player.getYRot()).scale(2.0));
        player.setXRot(30);
        spawned = true;
        if (lootTable != null) {
            String command = "loot spawn " + position.x + " " + (position.y + .2) + " " + position.z + " loot " + lootTable;
            server.execute(() -> server.getCommands().performPrefixedCommand(server.createCommandSourceStack(), command));
            return;
        }
        CreativeModeTabs.tryRebuildTabContents(game.level.enabledFeatures(), true, game.level.registryAccess());
        var providers = ItemPhysicGuns.getInstance().getProviders();
        var stack = CreativeModeTabs.allTabs().stream()
                .flatMap(tab -> tab.getSearchTabDisplayItems().stream())
                .filter(item -> BuiltInRegistries.ITEM.getKey(item.getItem()).getNamespace().equals(namespace))
                .filter(item -> {
                    var probe = new ItemEntity(game.level, player.getX(), player.getY(), player.getZ(), item);
                    return providers.stream().anyMatch(provider -> provider.canApplyTransform(probe));
                })
                .findFirst()
                .orElseThrow(() -> new IllegalStateException("No supported drop found in " + namespace));
        server.execute(() -> {
            var level = server.overworld();
            var drop = new ItemEntity(level, position.x, position.y + 0.2, position.z, stack.copy());
            drop.setUUID(dropId);
            drop.setDeltaMovement(Vec3.ZERO);
            drop.setNeverPickUp();
            level.addFreshEntity(drop);
        });
    }
}
