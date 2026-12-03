package ru.lavafrai.svogame.itemphysicguns.portable;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.UUID;
import java.util.concurrent.Executor;
import java.util.function.Function;

import static ru.lavafrai.svogame.itemphysicguns.portable.GameAccess.*;

final class Smoke {
    static final String RUN_ID = System.getProperty("itemphysicguns.smoke.id");
    private static final String MOD = System.getProperty("itemphysicguns.smoke.mod");
    private static final boolean REQUIRE_ITEMPHYSIC = Boolean.getBoolean("itemphysicguns.smoke.physics");
    private static final String LOOT = System.getProperty("itemphysicguns.smoke.loot");
    private static final String RECIPE = System.getProperty("itemphysicguns.smoke.recipe");
    private static final UUID DROP_ID = UUID.randomUUID();
    private static boolean opening;
    private static boolean spawned;
    private static int afterRender;

    static void rendered(Object drop, WeaponPose.Placement placement, boolean vanilla) {
        if (RUN_ID != null && (!vanilla || !REQUIRE_ITEMPHYSIC)
                && spawned && afterRender == 0 && placement.namespace().equals(MOD)
                && (LOOT != null || RECIPE != null || DROP_ID.equals(call("uuid", drop)))) {
            afterRender = 1;
        }
    }

    static void tick(Object game) {
        if (RUN_ID == null) return;
        Object gui = get("gui", game);
        Object screen = has("screen") ? get("screen", game) : call("guiScreen", gui);
        Object overlay = has("overlay") ? call("overlay", game) : call("guiOverlay", gui);
        if (!opening && overlay == null && (type("Title").isInstance(screen)
                || has("Onboarding") && type("Onboarding").isInstance(screen))) {
            opening = true;
            openWorld(game, screen);
            return;
        }
        Object level = get("level", game);
        Object player = get("player", game);
        Object server = call("server", game);
        if (level == null || player == null || server == null) return;
        if (!spawned && (int) get("playerTicks", player) > 20) {
            spawned = true;
            spawnDrop(level, player, server);
        }
        if (afterRender > 0 && ++afterRender == 40) {
            System.out.println("IPG_COMPAT_PASS " + RUN_ID);
            call("stop", game);
        }
    }

    private static void openWorld(Object game, Object screen) {
        Object options = get("options", game);
        set("pauseOnLostFocus", options, false);
        call("optionSet", call("frameLimit", options), 30);
        call("optionSet", call("renderDistance", options), 3);
        call("optionSet", call("simulationDistance", options), 5);
        String title = "IPG-Compatibility-" + RUN_ID;
        Object settings;
        if (has("difficultySettings")) {
            Object difficulty = call("difficultySettings", null, get("peaceful", null), false, false);
            settings = call("settings", null, title, get("creative", null), difficulty, true, get("worldData", null));
        } else {
            Object rules = has("emptyRules") ? call("emptyRules", null)
                    : call("gameRules", null, get("defaultFlags", null));
            settings = call("settings", null, title, get("creative", null), false,
                    get("peaceful", null), true, rules, get("worldData", null));
        }
        Object generation = call("worldOptions", null, 1L, false, false);
        Function<Object, Object> flat = access -> {
            Object registry = call("registry", access, get("worldPreset", null));
            Object flatPreset = call("holder", registry, get("flat", null));
            return call("dimensions", call("holderValue", flatPreset));
        };
        Object flow = call("worldFlows", game);
        if (parameterCount("createWorld") == 4) call("createWorld", flow, title, settings, generation, flat);
        else call("createWorld", flow, title, settings, generation, flat, screen);
    }

    private static void spawnDrop(Object level, Object player, Object server) {
        double yaw = Math.toRadians(((Number) call("yaw", player)).doubleValue());
        double x = (double) call("playerX", player) - 2 * Math.sin(yaw);
        double y = (double) call("playerY", player) + .2;
        double z = (double) call("playerZ", player) + 2 * Math.cos(yaw);
        call("setPitch", player, 30f);
        if (LOOT != null || RECIPE != null) {
            String position = x + " " + y + " " + z;
            String command;
            if (LOOT != null) {
                command = "loot spawn " + position + " loot " + LOOT;
            } else {
                String item = new String(Base64.getDecoder().decode(RECIPE), StandardCharsets.UTF_8);
                command = "summon minecraft:item " + position + " {PickupDelay:32767s,Item:" + item + "}";
            }
            ((Executor) server).execute(() ->
                    call("command", call("commands", server), call("commandSource", server), command));
            return;
        }
        Object flags = has("levelFlags") ? call("levelFlags", level) : get("defaultFlags", null);
        call("buildTabs", null, flags, true, call("levelRegistries", level));
        Object stack = selectStack();
        ((Executor) server).execute(() -> {
            Object world = call("overworld", server);
            Object drop = call("dropNew", null, world, x, y, z, call("stackCopy", stack));
            call("setUuid", drop, DROP_ID);
            call("keepDrop", drop);
            call("addEntity", world, drop);
        });
    }

    private static Object selectStack() {
        for (Object tab : (Iterable<?>) call("tabs", null)) {
            for (Object stack : (Iterable<?>) call("tabStacks", tab)) {
                var pose = WeaponPose.forStack(stack);
                if (pose != null && pose.namespace().equals(MOD)) return stack;
            }
        }
        throw new IllegalStateException("No supported drop found in " + MOD);
    }
}
