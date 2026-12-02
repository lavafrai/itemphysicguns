package ru.lavafrai.svogame.itemphysicguns.embededProviders

import net.minecraft.client.Minecraft
import net.minecraft.resources.ResourceLocation
import net.minecraft.world.entity.item.ItemEntity
import ru.lavafrai.svogame.itemphysicguns.ItemTransform

internal fun itemPoses(namespace: String, vararg poses: Pair<String, ItemTransform>) =
    poses.associate { (path, pose) -> ResourceLocation(namespace, path) to pose }

internal fun ItemEntity.has3dItemModel(): Boolean {
    val client = Minecraft.getInstance()
    val model = client.itemRenderer.getModel(item, client.level ?: return false, null, id)
    return model.isGui3d || model.isCustomRenderer
}
