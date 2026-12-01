package ru.lavafrai.svogame.itemphysicguns.worker.mixin;

import net.minecraft.world.entity.item.ItemEntity;
import org.spongepowered.asm.mixin.*;
import ru.lavafrai.svogame.itemphysicguns.pose.Pose;
import ru.lavafrai.svogame.itemphysicguns.worker.PreviewDrop;

@Mixin(ItemEntity.class)
abstract class PreviewDropMixin implements PreviewDrop {
    @Shadow @Final @Mutable public float bobOffs;
    @Unique private Pose itemstudio$pose;

    @Override public Pose itemstudio$getPose() {
        return itemstudio$pose;
    }

    @Override public void itemstudio$setPose(Pose pose) {
        bobOffs = 0;
        itemstudio$pose = pose;
    }
}
