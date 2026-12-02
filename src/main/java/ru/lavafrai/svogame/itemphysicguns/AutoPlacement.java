package ru.lavafrai.svogame.itemphysicguns;

import com.mojang.logging.LogUtils;
import net.minecraft.client.Minecraft;
import net.minecraft.core.BlockPos;
import net.minecraft.world.entity.item.ItemEntity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraftforge.client.event.ModelEvent;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.eventbus.api.IEventBus;
import java.util.WeakHashMap;

public final class AutoPlacement {
    // ItemPhysic can choose different ground offsets even for two drops of the same stack.
    private record Placement(ItemStack stack, ItemTransform base, BlockPos position, BlockState at, BlockState below, float pitch,
                             ItemTransform result, int misses, long retryAt) {
        boolean matches(ItemEntity entity, ItemTransform transform) {
            return pitch == entity.getXRot() && position.equals(entity.blockPosition()) && base.equals(transform)
                && at == entity.level().getBlockState(position) && below == entity.level().getBlockState(position.below())
                && ItemStack.matches(stack, entity.getItem());
        }
    }

    private static final WeakHashMap<ItemEntity, Placement> placements = new WeakHashMap<>();
    private static ItemEntity pending;
    private static ItemTransform pendingBase;

    public static ItemTransform resolve(ItemEntity entity, ItemTransform base) {
        if (!entity.onGround()) return base;
        Placement entry = placements.get(entity);
        if (entry != null && entry.matches(entity, base) &&
            (entry.retryAt == 0 || System.nanoTime() < entry.retryAt)) return entry.result;
        if (pending == null) {
            pending = entity;
            pendingBase = base;
        }
        return base;
    }

    public static void register(IEventBus modBus) {
        MinecraftForge.EVENT_BUS.addListener(AutoPlacement::afterTick);
        modBus.addListener(AutoPlacement::modelsChanged);
    }

    private static void afterTick(TickEvent.ClientTickEvent event) {
        if (event.phase == TickEvent.Phase.END) finishPending();
    }

    // Run outside world rendering, at most once per tick. The studio also flushes before a still export.
    public static void finishPending() {
        var entity = pending;
        if (entity == null) return;
        var base = pendingBase;
        pending = null;
        pendingBase = null;
        if (entity.level() != Minecraft.getInstance().level || entity.isRemoved() || !entity.onGround()) return;
        ItemTransform result = base;
        int misses = 0;
        long retryAt = 0;
        try {
            var delta = GroundProbe.measure(entity, base);
            result = new ItemTransform().translate(delta.x, delta.y, delta.z);
            result.plusAssign(base);
        } catch (GroundProbe.NoSilhouette ex) {
            var old = placements.get(entity);
            misses = old != null && old.matches(entity, base) ? old.misses + 1 : 1;
            if (misses <= 4) retryAt = System.nanoTime() + (100_000_000L << (misses - 1));
            else LogUtils.getLogger().debug("No silhouette for dropped {}", entity.getItem());
        } catch (RuntimeException ex) {
            LogUtils.getLogger().warn("Could not measure dropped {}. Using its adapter pose.", entity.getItem(), ex);
        }
        var position = entity.blockPosition();
        placements.put(entity, new Placement(entity.getItem().copy(), base, position,
            entity.level().getBlockState(position), entity.level().getBlockState(position.below()),
            entity.getXRot(), result, misses, retryAt));
    }

    private static void modelsChanged(ModelEvent.BakingCompleted event) {
        placements.clear();
        pending = null;
        pendingBase = null;
    }
}
