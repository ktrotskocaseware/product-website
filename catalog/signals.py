from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import CatalogProduct, CatalogProductPrice, Review
from .pricing import refresh_price_uah
from .ratings import recalculate_product_rating


@receiver(post_save, sender=Review)
def update_product_rating_after_review_save(sender, instance, **kwargs):
    recalculate_product_rating(instance.conditioner_id)


@receiver(post_delete, sender=Review)
def update_product_rating_after_review_delete(sender, instance, **kwargs):
    recalculate_product_rating(instance.conditioner_id)


@receiver([post_save, post_delete], sender=CatalogProductPrice)
def update_product_price_uah(sender, instance, raw=False, **kwargs):
    if raw:  # loaddata restores price_uah itself, and related rows may not exist yet
        return
    refresh_price_uah(CatalogProduct.objects.filter(id=instance.product_id))
