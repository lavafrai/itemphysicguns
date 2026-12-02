package ru.lavafrai.svogame.itemphysicguns.embededProviders

import net.minecraft.world.entity.item.ItemEntity
import ru.lavafrai.svogame.itemphysicguns.ItemTransform
import ru.lavafrai.svogame.itemphysicguns.ItemTransformationProvider

class GunsPlusPlusProvider : ItemTransformationProvider {
    private val pose = ItemTransform().translate(0f, 0f, -0.05f).rotateDegrees(y = 90f)

    override fun canApplyTransform(entity: ItemEntity) = entity.item.tag?.contains("gz_data") == true

    override fun getTransform(entity: ItemEntity, partialTicks: Float) = pose.copy().autoPlace(entity)
}
