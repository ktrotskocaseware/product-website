from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from company_info.models import CompanyInfo
from ks_klimat_kh.lead_messages import DUPLICATE_SUBMISSION_MESSAGE, build_order_confirmation_message
from ks_klimat_kh.money import format_uah
from ks_klimat_kh.query_params import clean_text, parse_positive_int
from ks_klimat_kh.rate_limit import check_rate_limit, get_client_ip, rate_limited_response
from ks_klimat_kh.seo import absolute_url, breadcrumb_schema, local_business_schema, product_schema
from ks_klimat_kh.submissions import SubmissionGuard
from ks_klimat_kh.telegram_notify import notify_conditioner_order

from .descriptions import product_description
from .forms import ConditionerOrderForm, ReviewForm
from .models import CatalogProduct, CatalogProductComponent, Color, Company, Review
from .product_specs import product_specs

PUBLIC_CATALOG_PRODUCT_TYPES = CatalogProduct.PUBLIC_TYPES

# Whitelisted sort options only: the "sort" query value is never interpolated
# into a query string, so an unrecognised value simply falls back to the
# default ordering instead of raising or reaching the database unescaped.
SORT_CHOICES = [
    ("", "За замовчуванням"),
    ("popularity", "За популярністю"),
    ("price_asc", "Спочатку дешевші"),
    ("price_desc", "Спочатку дорожчі"),
    ("rating", "За рейтингом"),
    ("area", "За площею"),
]
SORT_DB_ORDERING = {
    # No dedicated sales/views counter exists yet, so "popularity" uses the
    # review count as the closest available proxy.
    # nulls_last is explicit because PostgreSQL sorts NULL first in DESC order,
    # which would put products without reviews or prices at the top.
    "popularity": ("-rating_count", F("rating_avg").desc(nulls_last=True), "name"),
    "rating": (F("rating_avg").desc(nulls_last=True), "-rating_count", "name"),
    "area": (F("recommended_area_m2").asc(nulls_last=True), "name"),
    # price_uah is the UAH-converted price, so products priced in USD/EUR are
    # not compared against UAH prices as if the currencies were the same.
    "price_asc": (F("price_uah").asc(nulls_last=True), "name"),
    "price_desc": (F("price_uah").desc(nulls_last=True), "name"),
}
MAX_SEARCH_WORDS = 8
MAX_VISIBLE_REVIEWS = 50


# Any of these makes a page a filtered copy of the catalog. Other parameters,
# such as advertising tags, do not change the content and must not hide it.
FILTER_PARAMS = ("query", "color", "type", "stock", "warranty_min", "rating", "area_min", "area_max", "sort")


def _catalog_seo(request, page_number, company, companies):
    """The full catalog and each brand are landing pages with their own
    canonical address. All other filter combinations stay out of the index."""
    is_brand_page = company in companies
    heading = f"Кондиціонери {company} у Харкові" if is_brand_page else "Каталог кондиціонерів у Харкові"
    page_suffix = f" — сторінка {page_number}" if page_number > 1 else ""
    params = {"company": company} if is_brand_page else {}
    if page_number > 1:
        params["page"] = page_number
    query = f"?{urlencode(params)}" if params else ""
    return {
        "page_heading": heading,
        "seo_title": f"{heading}{page_suffix} | KS KLIMAT KH",
        "seo_description": (
            f"{heading}: інверторні та звичайні моделі, ціни, наявність, фільтр за типом, "
            f"площею приміщення та гарантією{page_suffix}."
        ),
        "seo_noindex": any(request.GET.get(name) for name in FILTER_PARAMS) or bool(company and not is_brand_page),
        "canonical_url": absolute_url(request, f"{reverse('catalog')}{query}"),
    }


def catalog(request):
    contacts = CompanyInfo.objects.first()
    search_query = clean_text(request.GET.get("query"))
    color_filter = clean_text(request.GET.get("color"))
    company_filter = clean_text(request.GET.get("company"))
    type_filter = clean_text(request.GET.get("type"))
    stock_filter = request.GET.get("stock", "")
    warranty_min = request.GET.get("warranty_min", "")
    rating_filter = request.GET.get("rating", "")
    area_min = request.GET.get("area_min", "")
    area_max = request.GET.get("area_max", "")
    sort = request.GET.get("sort", "")
    if sort not in SORT_DB_ORDERING:
        sort = ""
    page_number = request.GET.get("page", 1)

    conditioners = (
        CatalogProduct.objects.select_related("brand")
        .prefetch_related("colors", "prices", "images")
        .public()
        .order_by("name")
    )

    # Every word must match somewhere, so "Gree 12" finds a GREE product whose
    # name contains 12 even though the two are not adjacent.
    for word in search_query.split()[:MAX_SEARCH_WORDS]:
        conditioners = conditioners.filter(
            Q(name__icontains=word)
            | Q(model__icontains=word)
            | Q(brand__name__icontains=word)
            | Q(description__icontains=word)
        )

    if color_filter:
        conditioners = conditioners.filter(colors__name=color_filter)

    if company_filter:
        conditioners = conditioners.filter(brand__name=company_filter)

    if type_filter:
        conditioners = conditioners.filter(product_type=type_filter)

    if stock_filter == "in_stock":
        conditioners = conditioners.filter(is_in_stock=True)
    elif stock_filter == "out_of_stock":
        conditioners = conditioners.filter(is_in_stock=False)

    warranty_min_value = parse_positive_int(warranty_min)
    if warranty_min_value is not None:
        conditioners = conditioners.filter(warranty_months__gte=warranty_min_value)

    if rating_filter == "with_reviews":
        conditioners = conditioners.filter(rating_count__gt=0)
    elif rating_filter in {"3.5", "4.0", "4.5"}:
        conditioners = conditioners.filter(rating_count__gt=0, rating_avg__gte=rating_filter)

    area_min_value = parse_positive_int(area_min)
    area_max_value = parse_positive_int(area_max)
    if area_min_value is not None:
        conditioners = conditioners.filter(recommended_area_m2__gte=area_min_value)
    if area_max_value is not None:
        conditioners = conditioners.filter(recommended_area_m2__lte=area_max_value)

    if color_filter:
        conditioners = conditioners.distinct()

    if sort:
        conditioners = conditioners.order_by(*SORT_DB_ORDERING[sort])

    pagination_params = request.GET.copy()
    pagination_params.pop("page", None)

    paginator = Paginator(conditioners, 15)
    conditioners = paginator.get_page(page_number)

    colors = (
        Color.objects.filter(
            catalog_products__is_active=True,
            catalog_products__is_indexable=True,
            catalog_products__product_type__in=PUBLIC_CATALOG_PRODUCT_TYPES,
        )
        .values_list("name", flat=True)
        .distinct()
        .order_by("name")
    )
    companies = list(Company.objects.with_public_products().values_list("name", flat=True).order_by("name"))

    return render(
        request,
        "catalog/catalog.html",
        {
            **_catalog_seo(request, conditioners.number, company_filter, companies),
            "conditioners": conditioners,
            "search_query": search_query,
            "color_filter": color_filter,
            "company_filter": company_filter,
            "type_filter": type_filter,
            "stock_filter": stock_filter,
            "warranty_min": warranty_min,
            "rating_filter": rating_filter,
            "area_min": area_min,
            "area_max": area_max,
            "sort": sort,
            "sort_choices": SORT_CHOICES,
            "pagination_query": pagination_params.urlencode(),
            "contacts": contacts,
            "colors": colors,
            "companies": companies,
            "rating_choices": (
                ("with_reviews", "Є відгуки"),
                ("4.5", "4.5 і вище"),
                ("4.0", "4.0 і вище"),
                ("3.5", "3.5 і вище"),
            ),
            "type_choices": [
                choice for choice in CatalogProduct.TYPE_CHOICES if choice[0] in PUBLIC_CATALOG_PRODUCT_TYPES
            ],
            "structured_data": local_business_schema(request, contacts),
        },
    )


COMPONENT_ROLE_ORDER = {"indoor": 0, "outdoor": 1, "panel": 2, "remote": 3, "option": 4}
COMPONENT_ROLE_LABELS = {
    "indoor": "Внутрішній блок",
    "outdoor": "Зовнішній блок",
    "panel": "Панель керування",
    "remote": "Пульт керування",
    "option": "Додатково",
}


def _package_contents(conditioner):
    """Human-readable "what's in the box" list for a set/system product. The
    underlying component rows are internal (not sold on their own, no price
    of their own), so only their role and name are shown to the customer."""
    components = (
        conditioner.components.exclude(role=CatalogProductComponent.ROLE_COMPATIBLE_ACCESSORY)
        .select_related("component_product")
        .all()
    )
    ordered = sorted(
        components, key=lambda item: (COMPONENT_ROLE_ORDER.get(item.role, 99), item.component_product.name)
    )
    return [
        {
            "role_label": COMPONENT_ROLE_LABELS.get(item.role, item.get_role_display()),
            "name": item.component_product.name,
            "quantity": item.quantity,
        }
        for item in ordered
    ]


def _compatible_accessories(conditioner):
    """Accessories sold as their own catalog entry (e.g. a central
    controller) that a customer can additionally buy for this product,
    distinct from _package_contents: these are never bundled into the
    price and are not "in the box"."""
    links = conditioner.components.filter(
        role=CatalogProductComponent.ROLE_COMPATIBLE_ACCESSORY,
    ).select_related("component_product")
    return [link.component_product for link in links.order_by("component_product__name")]


def _product_seo_description(conditioner):
    """Mention only the facts that are actually known for this product."""
    facts = []
    if conditioner.primary_price_uah:
        facts.append(f"ціна {format_uah(conditioner.primary_price_uah)}")
    facts.append(f"виробник {conditioner.brand.name}")
    if conditioner.recommended_area_m2:
        facts.append(f"площа до {conditioner.recommended_area_m2} м²")
    if conditioner.warranty_months:
        facts.append(f"гарантія {conditioner.warranty_months} міс.")
    return f"{conditioner.name}: {', '.join(facts)}. Продаж і монтаж у Харкові."


def conditioner_detail(request, slug):
    conditioner = get_object_or_404(
        CatalogProduct.objects.select_related("brand").prefetch_related("colors", "prices", "images").public(),
        slug=slug,
    )
    contacts = CompanyInfo.objects.first()
    reviews = Review.objects.select_related("user").filter(conditioner=conditioner, is_superseded=False)
    review_summary = reviews.filter(rating__isnull=False).aggregate(avg=Avg("rating"), count=Count("id"))
    order_form = ConditionerOrderForm(conditioner=conditioner)
    gallery_images = conditioner.photos
    seo_image = absolute_url(request, gallery_images[0].url) if gallery_images else ""

    if request.method == "POST":
        limit = check_rate_limit(request, "conditioner_order")
        if limit.limited:
            return rate_limited_response(request, limit)
        order_form = ConditionerOrderForm(request.POST, conditioner=conditioner)
        if order_form.is_valid():
            guard = SubmissionGuard(request, "conditioner_order")
            if not guard.acquire():
                messages.info(request, DUPLICATE_SUBMISSION_MESSAGE)
                return redirect("conditioner_detail", slug=conditioner.slug)
            with guard, transaction.atomic():
                order = order_form.save(commit=False)
                order.conditioner = conditioner
                order.source_page = request.path
                order.client_ip = get_client_ip(request)
                order.price_amount = conditioner.primary_price
                order.price_currency = conditioner.primary_currency
                order.price_uah = conditioner.primary_price_uah
                order.save()
                notify_conditioner_order(order, absolute_url(request, request.get_full_path()))
            messages.success(request, build_order_confirmation_message(order.id), extra_tags="toast-order-accepted")
            return redirect("conditioner_detail", slug=conditioner.slug)

    return render(
        request,
        "catalog/conditioner_detail.html",
        {
            "seo_title": f"{conditioner.name} купити в Харкові | KS KLIMAT KH",
            "seo_description": _product_seo_description(conditioner),
            "description": product_description(conditioner),
            "technical_specs": product_specs(conditioner),
            "seo_image": seo_image,
            "structured_data": product_schema(request, conditioner, reviews),
            "breadcrumb_data": breadcrumb_schema(
                request,
                [
                    ("Головна", reverse("home")),
                    ("Каталог", reverse("catalog")),
                    (conditioner.name, request.path),
                ],
            ),
            "conditioner": conditioner,
            "gallery_images": gallery_images,
            "contacts": contacts,
            "reviews": reviews.order_by("-created_at")[:MAX_VISIBLE_REVIEWS],
            "review_rating_avg": review_summary["avg"],
            "review_rating_count": review_summary["count"],
            "order_form": order_form,
            "package_contents": _package_contents(conditioner),
            "compatible_accessories": _compatible_accessories(conditioner),
        },
    )


def conditioner_detail_legacy(request, conditioner_id):
    conditioner = get_object_or_404(CatalogProduct.objects.public().only("slug"), id=conditioner_id)
    return redirect("conditioner_detail", slug=conditioner.slug, permanent=True)


@require_POST
def add_review(request, conditioner_id):
    conditioner = get_object_or_404(CatalogProduct.objects.public(), id=conditioner_id)

    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Спочатку увійдіть у профіль, щоб залишити відгук.")
            # The review URL accepts only POST, so return to the product instead.
            product_url = reverse("conditioner_detail", args=[conditioner.slug])
            return redirect(f"{reverse('account_login')}?next={product_url}")
        limit = check_rate_limit(request, "review")
        if limit.limited:
            return rate_limited_response(request, limit)
        if Review.objects.filter(conditioner=conditioner, user=request.user).exists():
            messages.error(request, "Ви вже залишили відгук для цього товару.")
            return redirect("conditioner_detail", slug=conditioner.slug)
        form = ReviewForm(request.POST)
        if form.is_valid():
            review = form.save(commit=False)
            review.conditioner = conditioner
            review.user = request.user
            try:
                with transaction.atomic():
                    review.save()
            except IntegrityError:
                messages.error(request, "Ви вже залишили відгук для цього товару.")
            else:
                messages.success(request, "Відгук додано.")
        else:
            for field, errors in form.errors.items():
                field_label = form.fields.get(field).label if field in form.fields else field
                for error in errors:
                    messages.error(request, f"{field_label}: {error}")

    return redirect("conditioner_detail", slug=conditioner.slug)
