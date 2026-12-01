package ru.lavafrai.svogame.itemphysicguns.worker.mixin;

import net.minecraft.world.entity.item.ItemEntity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
import ru.lavafrai.svogame.itemphysicguns.ItemPhysicGuns;
import ru.lavafrai.svogame.itemphysicguns.ItemTransform;
import ru.lavafrai.svogame.itemphysicguns.pose.Pose;
import ru.lavafrai.svogame.itemphysicguns.worker.PreviewDrop;

@Mixin(value = ItemPhysicGuns.class, remap = false)
abstract class PreviewPoseMixin {
    @Inject(method = "getTransformationForItemOrNull", at = @At("RETURN"), cancellable = true)
    private void useEditedPose(ItemEntity entity, float partialTicks, CallbackInfoReturnable<ItemTransform> result) {
        Pose draft = ((PreviewDrop) entity).itemstudio$getPose();
        if (draft == null || Pose.IDENTITY.equals(draft)) return;
        var transform = new ItemTransform()
            .translate(draft.x(), draft.y(), draft.z())
            .rotateDegrees(draft.pitch(), draft.yaw(), draft.roll())
            .scale(draft.scale());
        var adapterTransform = result.getReturnValue();
        if (adapterTransform != null) transform.plusAssign(adapterTransform);
        result.setReturnValue(transform);
    }
}
