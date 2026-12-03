package ru.lavafrai.svogame.itemphysicguns.portable;

import java.lang.ref.WeakReference;
import java.util.Collections;
import java.util.Map;
import java.util.WeakHashMap;
import org.joml.Quaternionf;

import static ru.lavafrai.svogame.itemphysicguns.portable.GameAccess.call;
import static ru.lavafrai.svogame.itemphysicguns.portable.GameAccess.type;

public final class Hooks {
    private static final Map<Object, WeakReference<Object>> DROPS = Collections.synchronizedMap(new WeakHashMap<>());

    private Hooks() {}

    public static void extract(Object entity, Object state) {
        DROPS.put(state, new WeakReference<>(entity));
    }

    public static void apply(Object rendered, Object pose) {
        apply(rendered, pose, false);
    }

    public static void applyVanilla(Object rendered, Object pose) {
        apply(rendered, pose, true);
    }

    private static void apply(Object rendered, Object pose, boolean vanilla) {
        Object drop = type("Drop").isInstance(rendered) ? rendered : null;
        if (drop == null) {
            var reference = DROPS.get(rendered);
            if (reference != null) drop = reference.get();
        }
        if (drop == null) return;
        var transform = WeaponPose.forStack(call("dropItem", drop));
        if (transform != null) {
            if (vanilla && Boolean.TRUE.equals(call("onGround", drop))) {
                call("rotatePose", pose, new Quaternionf().rotateX((float) (Math.PI / 2)));
            }
            transform.apply(pose);
            Smoke.rendered(drop, transform, vanilla);
        }
    }

    public static void tick(Object minecraft) {
        Smoke.tick(minecraft);
    }
}
