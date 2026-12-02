package ru.lavafrai.svogame.itemphysicguns.portable;

import org.joml.Quaternionf;

import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.stream.Stream;

import static ru.lavafrai.svogame.itemphysicguns.portable.GameAccess.*;

final class WeaponPose {
    private record Step(float x, float y, float z, float pitch, float yaw, float roll, float scale) {
        void apply(Object stack) {
            call("movePose", stack, x, y, z);
            if (pitch != 0 || yaw != 0 || roll != 0) {
                call("rotatePose", stack, new Quaternionf().rotateXYZ(
                        (float) Math.toRadians(pitch), (float) Math.toRadians(yaw), (float) Math.toRadians(roll)));
            }
            if (scale != 1) call("scalePose", stack, scale, scale, scale);
        }
    }

    record Placement(String namespace, List<Step> steps) {
        void apply(Object pose) {
            for (var step : steps) step.apply(pose);
        }
    }

    private static Step step(float x, float y, float z, float pitch, float yaw, float roll) {
        return new Step(x, y, z, pitch, yaw, roll, 1);
    }

    private static final Step GUN = step(0, 0, -.05f, 0, 90, 0);
    private static final Step TACZ = step(0, 0, -.03f, 0, 90, 0);
    private static final Map<String, Step> POINT_BLANK = Map.of(
            "cantedrail", step(-.04f, .06f, -.085f, 0, 0, 0),
            "delta", step(-.03f, .18f, -.045f, 0, 0, 0),
            "foregrip", step(.13f, .20f, -.03f, 0, 0, 0),
            "grenade", step(0, .31f, .025f, 0, 0, 0));
    private static final Map<String, Step> SUPERB = Map.of(
            "knife", step(-.03f, .18f, -.035f, 0, 90, 0),
            "t_baton", step(.05f, .05f, .165f, 90, 0, 0),
            "steel_pipe", step(0, .15f, -.245f, -90, 0, 0),
            "tm_62", step(0, 0, 0, -90, 0, 0),
            "taser_electrode", step(0, .17f, .07f, 0, 0, 0),
            "handgun_ammo_box", step(0, .10f, -.33f, -90, 0, 0));
    private static final Map<String, Step> SCORCHED = Map.of(
            "bomb_lance", step(.19f, .29f, -.065f, 0, 0, 0),
            "crusader", step(-.19f, -.29f, -.25f, -75, 132, 0),
            "niami", step(.37f, -.13f, -.315f, 90, -12, 0),
            "reflex_sight", step(.09f, .33f, 0, 0, 0, 0),
            "rat_king_and_queen", step(.23f, .05f, -.30f, -90, 0, 0),
            "whizzbanger", step(-.25f, 0, -.715f, 40, 90, 0));

    static Placement forStack(Object stack) {
        Object item = call("stackItem", stack);
        String id = String.valueOf(call("itemId", get("items", null), item));
        int colon = id.indexOf(':');
        if (colon < 0) return null;
        String mod = id.substring(0, colon);
        String path = id.substring(colon + 1);
        return switch (mod) {
            case "tacz" -> tacz(item, stack, path);
            case "pointblank" -> pointBlank(item, path);
            case "superbwarfare" -> superb(stack, path);
            case "scguns" -> scorched(item, stack, path);
            case "minecraft" -> gunsPlusPlus(stack);
            default -> null;
        };
    }

    private static Placement tacz(Object item, Object stack, String path) {
        if (path.equals("modern_kinetic_gun") || isType(item.getClass(), "IGun")) {
            return externalId(item, stack, "getGunId").equals("tacz:m870")
                    ? pose("tacz", step(.05f, -.21f, -.01f, 0, 0, 0), TACZ) : pose("tacz", TACZ);
        }
        if (isType(item.getClass(), "IAttachment")) {
            var id = externalId(item, stack, "getAttachmentId");
            if (id.isEmpty() || id.contains("oem") || id.contains("extended_mag")) return pose("tacz");
            return pose("tacz", new Step(0, 0, -.03f, 0, -90, 0, 1.2f));
        }
        if (path.equals("ammo") && externalId(item, stack, "getAmmoId").equals("tacz:rpg_rocket")) {
            return pose("tacz", step(0, .14f, -.295f, -93, 0, 0));
        }
        return null;
    }

    private static Placement pointBlank(Object item, String path) {
        if (path.equals("m9")) return pose("pointblank", step(-.08f, .26f, .005f, 0, 0, 0), GUN);
        if (POINT_BLANK.containsKey(path)) return pose("pointblank", POINT_BLANK.get(path));
        return isType(item.getClass(), "GunItem") ? pose("pointblank", GUN) : null;
    }

    private static Placement superb(Object stack, String path) {
        if (SUPERB.containsKey(path)) return pose("superbwarfare", SUPERB.get(path));
        return switch (path) {
            case "aurelia_sceptre" -> pose("superbwarfare", step(-.02f, -.96f, -.42f, 30, 63, 0), GUN);
            case "javelin" -> pose("superbwarfare", step(.05f, .18f, -.125f, -90, 0, 3), GUN);
            case "electric_baton" -> isOpen(stack)
                    ? pose("superbwarfare", step(.03f, .25f, .045f, 0, 0, 0)) : null;
            default -> tagged(stack, "superbwarfare:gun", "superbwarfare:guns")
                    ? pose("superbwarfare", GUN) : null;
        };
    }

    private static Placement scorched(Object item, Object stack, String path) {
        if (path.equals("gun_shelf")) return pose("scguns", step(0, 0, -.10f, 0, 0, 0));
        boolean gun = isType(item.getClass(), "GunItem") || tagged(stack, "scguns:guns", "c:guns", "forge:guns");
        var preset = SCORCHED.get(path);
        if (preset != null) return gun ? pose("scguns", preset, GUN) : pose("scguns", preset);
        return gun ? pose("scguns", GUN) : null;
    }

    private static Placement gunsPlusPlus(Object stack) {
        if (has("itemModel")) {
            var model = call("component", stack, get("itemModel", null));
            if (model != null && model.toString().startsWith("ggunz:")) return pose("ggunz", GUN);
        }
        return contains(stack, "gz_data") ? pose("ggunz", GUN) : null;
    }

    private static boolean contains(Object stack, String key) {
        if (has("dataContains")) {
            var data = call("component", stack, get("customData", null));
            return data != null && Boolean.TRUE.equals(call("dataContains", data, key));
        }
        Object tag = tag(stack);
        return tag != null && Boolean.TRUE.equals(call("nbtContains", tag, key));
    }

    private static boolean isOpen(Object stack) {
        Object tag = tag(stack);
        if (tag == null) return false;
        Object value = call("nbtBoolean", tag, "Open");
        if (value instanceof Optional<?> optional) return optional.isPresent() && Boolean.TRUE.equals(optional.get());
        return Boolean.TRUE.equals(value);
    }

    private static Object tag(Object stack) {
        if (has("stackTag")) return call("stackTag", stack);
        var data = call("component", stack, get("customData", null));
        return data == null ? null : call("tagCopy", data);
    }

    private static boolean tagged(Object stack, String... ids) {
        Object stream = has("stackTags") ? call("stackTags", stack) : call("holderTags", call("stackHolder", stack));
        try (var tags = (Stream<?>) stream) {
            var names = List.of(ids);
            return tags.anyMatch(tag -> names.contains(call("tagId", tag).toString()));
        }
    }

    private static boolean isType(Class<?> type, String name) {
        while (type != null) {
            if (type.getSimpleName().equals(name)) return true;
            for (var contract : type.getInterfaces()) {
                if (isType(contract, name)) return true;
            }
            type = type.getSuperclass();
        }
        return false;
    }

    private static String externalId(Object item, Object stack, String name) {
        try {
            var member = item.getClass().getMethod(name, stack.getClass());
            Object value = member.invoke(item, stack);
            return value == null ? "" : value.toString();
        } catch (ReflectiveOperationException error) {
            return "";
        }
    }

    private static Placement pose(String mod, Step... steps) {
        return new Placement(mod, List.of(steps));
    }
}
