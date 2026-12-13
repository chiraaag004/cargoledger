"""The shipment 'golden record': one structured record merged from the commercial invoice, packing list and
shipping instructions. Agents fill it, the reviewer corrects it, the documents are drawn from it, and its
canonical JSON is one of the leaves anchored on the blockchain."""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str = Field(description="Cargo description exactly as written")
    hs_code: Optional[str] = Field(default=None, description="Harmonized System code as a string, e.g. '8479.50'")
    country_of_origin: Optional[str] = Field(default=None, description="Origin country of the goods")
    quantity: Optional[float] = Field(default=None, description="Quantity")
    unit_price: Optional[float] = Field(default=None, description="Price per unit")
    total_value: Optional[float] = Field(default=None, description="Line total value")


class Packing(BaseModel):
    package_count: Optional[int] = Field(default=None, description="Number of packages")
    package_type: Optional[str] = Field(default=None, description="Cartons, Pallets, Crates…")
    gross_weight_kg: Optional[float] = Field(default=None, description="Total gross weight in kg")
    net_weight_kg: Optional[float] = Field(default=None, description="Total net weight in kg")
    volume_cbm: Optional[float] = Field(default=None, description="Total volume in cubic metres")
    marks: Optional[str] = Field(default=None, description="Shipping marks and numbers")


class Routing(BaseModel):
    pol: Optional[str] = Field(default=None, description="Port of Loading")
    pod: Optional[str] = Field(default=None, description="Port of Discharge")
    place_of_receipt: Optional[str] = Field(default=None, description="Place of receipt")
    place_of_delivery: Optional[str] = Field(default=None, description="Place of delivery")
    container_type: Optional[str] = Field(default=None, description="20GP, 40HC, LCL…")
    freight_terms: Optional[str] = Field(default=None, description="Freight Prepaid or Freight Collect")
    vessel: Optional[str] = Field(default=None, description="Vessel / voyage")


class ShipmentRecord(BaseModel):
    invoice_number: Optional[str] = Field(default=None, description="Commercial invoice number as a string")
    invoice_date: Optional[str] = Field(default=None, description="Invoice date as written")
    shipper: Optional[str] = Field(default=None, description="Exporter name and address")
    consignee: Optional[str] = Field(default=None, description="Importer name and address")
    notify_party: Optional[str] = Field(default=None, description="Notify party")
    incoterms: Optional[str] = Field(default=None, description="FOB, CIF, EXW…")
    currency: Optional[str] = Field(default="USD", description="Invoice currency")
    total_invoice_value: Optional[float] = Field(default=None, description="Declared invoice total")
    goods: List[LineItem] = Field(default_factory=list, description="Commercial line items")
    packing: Packing = Field(default_factory=Packing)
    routing: Routing = Field(default_factory=Routing)


def blank_record() -> dict:
    return ShipmentRecord().model_dump()


def normalise(record: dict) -> dict:
    """Validate and fill defaults; HS codes stay strings ('8479.50' never becomes 8479.5)."""
    rec = ShipmentRecord.model_validate(record or {}).model_dump()
    for g in rec["goods"]:
        if g.get("hs_code") is not None:
            g["hs_code"] = str(g["hs_code"]).strip() or None
    return rec
