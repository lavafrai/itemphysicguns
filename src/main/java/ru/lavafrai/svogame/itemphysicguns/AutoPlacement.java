package ru.lavafrai.svogame.itemphysicguns;

import com.google.common.cache.Cache;
import com.google.common.cache.CacheBuilder;
import com.mojang.blaze3d.vertex.PoseStack;
import com.mojang.logging.LogUtils;
import net.minecraft.client.Minecraft;
import net.minecraft.client.resources.model.BakedModel;
import net.minecraft.core.BlockPos;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraftforge.client.event.ModelEvent;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.event.level.LevelEvent;
import net.minecraftforge.eventbus.api.IEventBus;
import org.joml.Matrix4f;
import org.joml.Vector3f;
import java.util.WeakHashMap;
import java.util.concurrent.TimeUnit;

public final class AutoPlacement {
    // Keep the last result on each drop so drawing another frame does not serialize NBT or resolve its model.
    private static final class Placement {
        final ItemStack stack;
        final ItemTransform base;
        final BlockPos position;
        final BlockState at, below;
        final float pitch;
        Measurement measurement;
        ItemTransform result;
        int misses;

        Placement(ItemEntity entity, ItemTransform base) {
            this.stack = entity.getItem().copy();
            this.base = base;
            this.position = entity.blockPosition();
            this.at = entity.level().getBlockState(position);
            this.below = entity.level().getBlockState(position.below());
            this.pitch = entity.getXRot();
        }

        boolean matches(ItemEntity entity) {
            return pitch == entity.getXRot() && position.equals(entity.blockPosition())
                && at == entity.level().getBlockState(position) && below == entity.level().getBlockState(position.below())
                && ItemStack.matches(stack, entity.getItem());
        }

        PoseKey key(ItemEntity entity) {
            var pose = new PoseStack();
            base.applyTo(pose);
            var model = Minecraft.getInstance().getItemRenderer().getModel(entity.getItem(), entity.level(), null, entity.getId());
            return new PoseKey(stack.save(new CompoundTag()), model, pose.last().pose(), pitch, at, below);
        }

        ItemTransform use(Measurement measured) {
            measurement = measured;
            result = base;
            if (measured.delta != null) {
                var delta = measured.delta;
                result = new ItemTransform().translate(delta.x, delta.y, delta.z);
                result.plusAssign(base);
            }
            return result;
        }
    }

    private record PoseKey(CompoundTag stack, BakedModel model, Matrix4f pose, float pitch, BlockState at, BlockState below) {}

    private record Measurement(Vector3f delta, float bob, long retryAt) {
        boolean current() {
            return retryAt == 0 || System.nanoTime() < retryAt;
        }
    }

    private static final long MISS_COOLDOWN = TimeUnit.SECONDS.toNanos(10);
    private static final long REPEATED_MISS_COOLDOWN = TimeUnit.MINUTES.toNanos(2);
    private static final Cache<PoseKey, Measurement> measurements = CacheBuilder.newBuilder().concurrencyLevel(1)
        .maximumSize(256).expireAfterAccess(5, TimeUnit.MINUTES).build();
    private static final WeakHashMap<ItemEntity, Placement> placements = new WeakHashMap<>();
    private static ItemEntity pending;

    // Let ItemPhysic use the same random ground offset that was present in the measured image.
    public static float groundBob(ItemEntity entity) {
        var entry = placements.get(entity);
        return entry != null && entry.measurement != null && entry.measurement.delta != null
            && entity.onGround() && entry.matches(entity) ? entry.measurement.bob : entity.bobOffs;
    }

    public static ItemTransform resolve(ItemEntity entity, ItemTransform base) {
        if (!entity.onGround()) return base;
        var entry = placements.get(entity);
        boolean matches = entry != null && entry.base.equals(base) && entry.matches(entity);
        if (matches && entry.measurement != null && entry.measurement.current()) return entry.result;
        if (pending != null) return base;
        if (!matches) {
            entry = new Placement(entity, base);
            placements.put(entity, entry);
        }
        var cached = measurements.getIfPresent(entry.key(entity));
        if (cached != null && cached.current()) return entry.use(cached);
        pending = entity;
        return base;
    }

    public static void register(IEventBus modBus) {
        MinecraftForge.EVENT_BUS.addListener(AutoPlacement::afterTick);
        MinecraftForge.EVENT_BUS.addListener((LevelEvent.Unload event) -> {
            if (event.getLevel().isClientSide()) clear();
        });
        modBus.addListener((ModelEvent.BakingCompleted event) -> clear());
    }

    private static void afterTick(TickEvent.ClientTickEvent event) {
        if (event.phase == TickEvent.Phase.END) finishPending();
    }

    // Run outside world rendering, at most once per tick. The studio also flushes before a still export.
    public static void finishPending() {
        var entity = pending;
        if (entity == null) return;
        pending = null;
        if (entity.level() != Minecraft.getInstance().level || entity.isRemoved() || !entity.onGround()) return;
        var entry = placements.get(entity);
        if (entry == null || !entry.matches(entity)) return;
        var key = entry.key(entity);
        Measurement measured;
        try {
            measured = new Measurement(GroundProbe.measure(entity, entry.base), entity.bobOffs, 0);
        } catch (GroundProbe.NoSilhouette ex) {
            int misses = ++entry.misses;
            if (!ex.hasCompleteView && misses < 5) {
                entry.use(new Measurement(null, 0, System.nanoTime() + (100_000_000L << (misses - 1))));
                return;
            }
            var previous = measurements.getIfPresent(key);
            long cooldown = previous == null ? MISS_COOLDOWN : REPEATED_MISS_COOLDOWN;
            measured = new Measurement(null, 0, System.nanoTime() + cooldown);
        } catch (RuntimeException ex) {
            LogUtils.getLogger().warn("Could not measure dropped {}. Using its adapter pose.", entity.getItem(), ex);
            entry.use(new Measurement(null, 0, 0));
            return;
        }
        measurements.put(key, measured);
        entry.use(measured);
    }

    private static void clear() {
        measurements.invalidateAll();
        placements.clear();
        pending = null;
    }
}
