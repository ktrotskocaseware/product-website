from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations
from django.db.models import Avg, Count


def recalculate_active_review_rating_cache(apps, schema_editor):
    CatalogProduct = apps.get_model("catalog", "CatalogProduct")
    Review = apps.get_model("catalog", "Review")

    CatalogProduct.objects.update(rating_avg=None, rating_count=0)
    ratings = (
        Review.objects.filter(rating__isnull=False, is_superseded=False)
        .values("conditioner_id")
        .annotate(avg=Avg("rating"), count=Count("id"))
    )
    for rating in ratings.iterator():
        rating_avg = Decimal(str(rating["avg"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        CatalogProduct.objects.filter(pk=rating["conditioner_id"]).update(
            rating_avg=rating_avg,
            rating_count=rating["count"],
        )


class Migration(migrations.Migration):
    dependencies = [("catalog", "0015_conditionerorder_catalog_con_status_31d865_idx_and_more")]

    operations = [migrations.RunPython(recalculate_active_review_rating_cache, migrations.RunPython.noop)]
