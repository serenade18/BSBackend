from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStamped


class Review(TimeStamped):
    """A buyer's stars, and a few words if they like, for a product they bought and received. One per buyer and
    product: rating again replaces it."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting"
        PUBLISHED = "published", "Published"
        HIDDEN = "hidden", "Hidden"

    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="reviews")
    order = models.ForeignKey("orders.Order", on_delete=models.CASCADE, related_name="reviews")
    email = models.EmailField(help_text="The order's email, in lower case. Never shown to shoppers")
    name = models.CharField(max_length=80, help_text='As shown to shoppers: "Jane W."')
    bought = models.CharField(max_length=120, blank=True, help_text='The size and colour, "256GB · Titanium Black"')
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    text = models.TextField(max_length=1500, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reply = models.TextField(max_length=1000, blank=True, help_text="Bigstore's answer, shown under the review")
    replied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["product", "email"], name="one_review_per_buyer"),
            models.CheckConstraint(condition=Q(rating__gte=1, rating__lte=5), name="review_1_to_5_stars"),
        ]

    def __str__(self):
        return f"{self.rating}/5 {self.product} by {self.name}"
