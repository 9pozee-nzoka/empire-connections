# views.py
import json
import requests
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import JsonResponse, HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone

from decouple import config
from django_daraja.mpesa.core import MpesaClient

from .forms import UserRegistrationForm, ProfileUpdateForm
from .models import SubscriberProfile, ServicePlan, MpesaPayment
from .utils import scan_networks, connect_to_network


# -----------------------------
# General Views
# -----------------------------
def welcome(request):
    return render(request, 'subscription/welcome.html')


@login_required
def dashboard(request):
    profile, _ = SubscriberProfile.objects.get_or_create(user=request.user)
    return render(request, 'subscription/dashboard.html', {
        'user': request.user,
        'profile': profile,
    })


def plans(request):
    plans = ServicePlan.objects.all()
    return render(request, 'subscription/plans.html', {'plans': plans})


@login_required
def profile_view(request):
    profile = request.user.subscriberprofile
    return render(request, "subscription/profile.html", {"profile": profile})


def available_networks(request):
    
    if request.method == 'POST':
        ssid = request.POST['ssid']
        password = request.POST.get('password', '')
        success = connect_to_network(ssid, password)
        return render(request, 'subscription/networks_list.html', {
            'networks': scan_networks(),
            'message': f"Connected to {ssid}" if success else f"Failed to connect to {ssid}"
        })
    return render(request, 'subscription/networks_list.html', {
        'networks': scan_networks()
    })


# -----------------------------
# Registration & Profile
# -----------------------------
def register(request):
    if request.method == 'POST':
        form = UserRegistrationForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('dashboard')
    else:
        form = UserRegistrationForm()
    return render(request, 'subscription/register.html', {'form': form})


@login_required
def manage_profile(request):
    profile = request.user.subscriberprofile
    if request.method == 'POST':
        form = ProfileUpdateForm(
            request.POST,
            request.FILES,
            instance=profile,
            user=request.user
        )
        if form.is_valid():
            form.save()
            return redirect('manage_profile')
    else:
        form = ProfileUpdateForm(instance=profile, initial={
            'email': request.user.email,
            'first_name': request.user.first_name,
            'last_name': request.user.last_name,
        }, user=request.user)
    return render(request, 'subscription/manage-profile.html', {'form': form})


# -----------------------------
# Mpesa STK Push
# -----------------------------
@require_POST
def initiate_stk(request):
    phone = request.POST['phone']
    amount = request.POST['amount']

    cl = MpesaClient()
    callback_url = request.build_absolute_uri(reverse('mpesa_callback'))
    account_reference = "REF123"
    transaction_desc = "ISP Subscription"

    response = cl.stk_push(
        phone_number=phone,
        amount=int(amount),
        account_reference=account_reference,
        transaction_desc=transaction_desc,
        callback_url=callback_url,
    )
    return JsonResponse(response)


@login_required
def subscribe_to_plan(request, plan_id):
    plan = get_object_or_404(ServicePlan, pk=plan_id)
    profile = request.user.subscriberprofile
    phone = profile.phone_number

    cl = MpesaClient()
    callback_url = request.build_absolute_uri(reverse('mpesa_callback'))
    response = cl.stk_push(
        phone_number=phone,
        amount=int(plan.price),
        account_reference=f"Plan-{plan.id}",
        transaction_desc=f"Subscription for {plan.name}",
        callback_url=callback_url,
    )
    return redirect('subscribe_success', plan_id=plan.id)


@login_required
def subscribe_success(request, plan_id):
    plan = get_object_or_404(ServicePlan, pk=plan_id)
    return render(request, 'subscription/subscribe_success.html', {
        'plan': plan,
        'message': "STK Push sent! Check your phone to complete payment."
    })


# -----------------------------
# Mpesa Callback
# -----------------------------
@csrf_exempt
def mpesa_callback(request):
    """Handle Safaricom STK callback and save MpesaPayment."""
    data = json.loads(request.body.decode('utf-8'))
    body = data.get("Body", {}).get("stkCallback", {})

    MpesaPayment.objects.create(
        merchant_request_id=body.get("MerchantRequestID"),
        checkout_request_id=body.get("CheckoutRequestID"),
        result_code=body.get("ResultCode"),
        result_desc=body.get("ResultDesc"),
        amount=_get_item(body, "Amount"),
        phone_number=_get_item(body, "PhoneNumber"),
        account_reference=_get_item(body, "AccountReference"),
        transaction_date=timezone.now()
    )

    return JsonResponse({"ResultCode": 0, "ResultDesc": "Callback received"})


def _get_item(body, name):
    """Helper to safely extract values from CallbackMetadata."""
    items = body.get("CallbackMetadata", {}).get("Item", [])
    for item in items:
        if item.get("Name") == name:
            return item.get("Value")
    return None
