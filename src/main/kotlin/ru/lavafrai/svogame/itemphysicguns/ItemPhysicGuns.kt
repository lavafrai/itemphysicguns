package ru.lavafrai.svogame.itemphysicguns

import net.minecraft.world.entity.item.ItemEntity
import ru.lavafrai.svogame.itemphysicguns.embededProviders.GunsPlusPlusProvider
import java.util.function.Predicate

class ItemPhysicGuns private constructor(isLoaded: Predicate<String>) {
    val providers = mutableListOf<ItemTransformationProvider>()

    companion object {
        const val MODID = "itemphysicguns"
        private lateinit var instance: ItemPhysicGuns

        @JvmStatic
        fun getInstance(): ItemPhysicGuns = instance

        @JvmStatic
        fun initialize(isLoaded: Predicate<String>) {
            instance = ItemPhysicGuns(isLoaded)
        }
    }

    init {
        check(isLoaded.test("itemphysic") || isLoaded.test("itemphysiclite")) {
            "ItemPhysic Guns requires ItemPhysic or ItemPhysic Lite."
        }
        if (isLoaded.test("tacz")) ProviderHelper.registerTacz(providers)
        if (isLoaded.test("superbwarfare")) ProviderHelper.registerSuperbWarfare(providers)
        if (isLoaded.test("pointblank")) ProviderHelper.registerVicsPointBlank(providers)
        if (isLoaded.test("scguns")) ProviderHelper.registerScorchedGuns2(providers)
        providers.add(GunsPlusPlusProvider())
    }

    fun getTransformationForItemOrNull(
        entity: ItemEntity,
        partialTicks: Float
    ): ItemTransform? {
        for (provider in providers) {
            if (provider.canApplyTransform(entity)) {
                return provider.getTransform(entity, partialTicks)
            }
        }
        return null
    }
}
