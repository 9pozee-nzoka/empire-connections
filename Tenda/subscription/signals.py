# signals.py
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import timedelta

from .models import SubscriberProfile, ServicePlan, Subscription, MpesaPayment

User = get_user_model()


@receiver(post_save, sender=User)
def create_profile(sender, instance, created, **kwargs):
    if created:
        SubscriberProfile.objects.create(user=instance)


@receiver(post_save, sender=User)
def save_profile(sender, instance, **kwargs):
    instance.subscriberprofile.save()


@receiver(post_save, sender=MpesaPayment)
def handle_mpesa_callback(sender, instance, created, **kwargs):
    """
    This is triggered when an MpesaPayment is saved.
    Works with django-daraja's MpesaPayment model.
    """
    if not created:
        return

    if str(instance.result_code) == "0":  # ✅ Successful STK push
        # Extract plan from account reference e.g. "Plan-3"
        account_ref = getattr(instance, "account_reference", None)
        if not account_ref or "-" not in account_ref:
            return  # invalid reference, ignore

        try:
            plan_id = int(account_ref.split("-")[1])
            plan = ServicePlan.objects.get(pk=plan_id)
        except (ValueError, ServicePlan.DoesNotExist):
            return

        # Find profile via MSISDN (phone number)
        profile = SubscriberProfile.objects.filter(phone_number=instance.phone_number).first()
        if profile:
            # ✅ Create subscription (instead of mistakenly creating ServicePlan again)
            Subscription.objects.create(
                subscriber=profile,
                plan=plan,
                expires=timezone.now() + timedelta(hours=plan.duration_hours),
                checkout_id=instance.checkout_request_id,
            )
            profile.is_active = True
            profile.save()