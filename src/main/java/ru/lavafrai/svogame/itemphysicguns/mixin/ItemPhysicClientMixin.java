package ru.lavafrai.svogame.itemphysicguns.mixin;

import com.mojang.blaze3d.vertex.PoseStack;
import net.minecraft.client.renderer.MultiBufferSource;
import net.minecraft.client.renderer.entity.ItemRenderer;
import net.minecraft.util.RandomSource;
import net.minecraft.world.entity.item.ItemEntity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.Redirect;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
import ru.lavafrai.svogame.itemphysicguns.AutoPlacement;
import ru.lavafrai.svogame.itemphysicguns.CompatibilitySmoke;
import ru.lavafrai.svogame.itemphysicguns.GroundProbe;
import ru.lavafrai.svogame.itemphysicguns.ItemPhysicGuns;
import team.creative.itemphysic.client.ItemPhysicClient;
import team.creative.itemphysiclite.ItemPhysicLite;

// The config plugin selects whichever ItemPhysic renderer is installed.
@Mixin({ItemPhysicClient.class, ItemPhysicLite.class})
abstract class ItemPhysicClientMixin {
    @Redirect(method = "render", at = @At(value = "FIELD", target = "Lnet/minecraft/world/entity/item/ItemEntity;bobOffs:F"), require = 0)
    private static float useMeasuredGroundOffset(ItemEntity entity) {
        return AutoPlacement.groundBob(entity);
    }

    @Inject(
        method = "render",
        at = @At(
            value = "INVOKE",
            target = "Lcom/mojang/blaze3d/vertex/PoseStack;mulPose(Lorg/joml/Quaternionf;)V",
            ordinal = 1,
            shift = At.Shift.AFTER
        )
    )
    private static void injectCustomRotation(
            ItemEntity entity,
            float entityYaw,
            float partialTicks,
            PoseStack pose,
            MultiBufferSource buffer,
            int packedLight,
            ItemRenderer itemRenderer,
            RandomSource rand,
            CallbackInfoReturnable<Boolean> cir
    ) {
        if (GroundProbe.applyProbePose(entity, pose)) return;
        var transform = ItemPhysicGuns.getInstance().getTransformationForItemOrNull(entity, entity.getAge());
        if (transform != null) {
            transform.applyTo(pose);
            CompatibilitySmoke.rendered(entity);
        }
    }
}
