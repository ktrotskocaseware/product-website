from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render

from catalog.models import Company
from company_info.models import CompanyInfo
from ks_klimat_kh.lead_messages import DUPLICATE_SUBMISSION_MESSAGE, build_order_confirmation_message
from ks_klimat_kh.rate_limit import check_rate_limit, get_client_ip, rate_limited_response
from ks_klimat_kh.seo import absolute_url, local_business_schema
from ks_klimat_kh.submissions import SubmissionGuard
from ks_klimat_kh.telegram_notify import notify_home_order, notify_service_order

from .forms import OrderForm, ServiceOrderForm
from .models import AirConditioningService, Order, ServiceOrder, ServiceOrderItem


def service(request):
    contacts = CompanyInfo.objects.first()
    services = AirConditioningService.objects.all()
    form = ServiceOrderForm(services_queryset=services)

    if request.method == "POST":
        limit = check_rate_limit(request, "service_order")
        if limit.limited:
            return rate_limited_response(request, limit)
        form = ServiceOrderForm(request.POST, services_queryset=services)
        if form.is_valid():
            guard = SubmissionGuard(request, "service_order")
            if not guard.acquire():
                messages.info(request, DUPLICATE_SUBMISSION_MESSAGE)
                return redirect("service")
            with guard, transaction.atomic():
                selected_services = list(form.cleaned_data["services"])
                order = ServiceOrder.objects.create(
                    name=form.cleaned_data["name"],
                    phone=form.cleaned_data["phone"],
                    place=", ".join(item.service_name for item in selected_services),
                    address=form.cleaned_data["address"],
                    source_page=request.path,
                    client_ip=get_client_ip(request),
                )
                ServiceOrderItem.objects.bulk_create(
                    [
                        ServiceOrderItem(
                            order=order,
                            service=item,
                            name_snapshot=item.service_name,
                            price_snapshot=item.service_price,
                        )
                        for item in selected_services
                    ]
                )
                notify_service_order(order, absolute_url(request, request.get_full_path()))
            messages.success(request, build_order_confirmation_message(order.id), extra_tags="toast-order-accepted")
            return redirect("service")

    return render(
        request,
        "service/service.html",
        {
            "seo_title": "Ремонт і сервіс кондиціонерів у Харкові | KS KLIMAT KH",
            "seo_description": (
                "Ремонт, діагностика, чистка та сервісне обслуговування кондиціонерів у Харкові. "
                "Актуальні ціни на послуги та швидке оформлення заявки."
            ),
            "contacts": contacts,
            "services": services,
            "form": form,
            "structured_data": local_business_schema(request, contacts),
        },
    )


def home(request):
    contacts = CompanyInfo.objects.first()
    companies = Company.objects.filter(catalog_products__isnull=False).distinct().order_by("name")
    form = OrderForm()

    if request.method == "POST":
        limit = check_rate_limit(request, "home_order")
        if limit.limited:
            return rate_limited_response(request, limit)
        form = OrderForm(request.POST)
        if form.is_valid():
            guard = SubmissionGuard(request, "home_order")
            if not guard.acquire():
                messages.info(request, DUPLICATE_SUBMISSION_MESSAGE)
                return redirect("home")
            with guard, transaction.atomic():
                order = Order.objects.create(
                    name=form.cleaned_data["name"],
                    phone=form.cleaned_data["phone"],
                    place=form.cleaned_data["option"],
                    source_page=request.path,
                    client_ip=get_client_ip(request),
                )
                notify_home_order(order, absolute_url(request, request.get_full_path()))
            messages.success(request, build_order_confirmation_message(order.id), extra_tags="toast-order-accepted")
            return redirect("home")

    return render(
        request,
        "home/home.html",
        {
            "seo_title": "Чистка кондиціонерів у Харкові | KS KLIMAT KH",
            "seo_description": (
                "Комплексна чистка кондиціонерів у Харкові: розбір внутрішнього блоку, мийка фільтрів, "
                "теплообмінника, вентилятора, дренажу та зовнішнього блоку."
            ),
            "contacts": contacts,
            "companies": companies,
            "form": form,
            "structured_data": local_business_schema(request, contacts),
        },
    )


def policy(request):
    contacts = CompanyInfo.objects.first()

    return render(
        request,
        "policy/policy.html",
        {
            "seo_title": "Політика конфіденційності | KS KLIMAT KH",
            "seo_description": "Політика конфіденційності сайту KS KLIMAT KH: як ми збираємо, використовуємо та захищаємо персональні дані.",
            "seo_noindex": True,
            "contacts": contacts,
        },
    )
