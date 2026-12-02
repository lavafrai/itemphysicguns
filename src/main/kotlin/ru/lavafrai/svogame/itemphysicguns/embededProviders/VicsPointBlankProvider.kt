package ru.lavafrai.svogame.itemphysicguns.embededProviders

import com.vicmatskiv.pointblank.item.GunItem
import net.minecraft.core.registries.BuiltInRegistries
import net.minecraft.world.entity.item.ItemEntity
import ru.lavafrai.svogame.itemphysicguns.ItemTransform
import ru.lavafrai.svogame.itemphysicguns.ItemTransformationProvider

class VicsPointBlankProvider : ItemTransformationProvider {
    private val gunPose = ItemTransform().translate(0f, 0f, -0.05f).rotateDegrees(y = 90f)
    private val poses = itemPoses("pointblank",
        "m9" to ItemTransform().translate(-0.08f, 0.26f, 0.005f).followedBy(gunPose),
        "cantedrail" to ItemTransform().translate(-0.04f, 0.06f, -0.085f),
        "delta" to ItemTransform().translate(-0.03f, 0.18f, 0.045f),
        "foregrip" to ItemTransform().translate(0.13f, 0.20f, -0.03f).rotateDegrees(y = 90f),
        "grenade" to ItemTransform().translate(0f, 0.31f, 0.025f),
    )

    override fun canApplyTransform(entity: ItemEntity) =
        entity.item.item is GunItem || BuiltInRegistries.ITEM.getKey(entity.item.item) in poses

    override fun getTransform(entity: ItemEntity, partialTicks: Float) =
        (poses[BuiltInRegistries.ITEM.getKey(entity.item.item)] ?: gunPose).copy().autoPlace(entity)
}
