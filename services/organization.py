"""مشخصات سازمان؛ لوگو همراه بانک اطلاعاتی نگهداری می‌شود."""
from dataclasses import dataclass


FIELDS = (
    ("name", "نام سازمان"), ("economic_code", "شماره اقتصادی"),
    ("national_id", "شناسه ملی"), ("registration_number", "شماره ثبت"),
    ("phone", "تلفن"), ("mobile", "موبایل"), ("fax", "فکس"),
    ("address", "آدرس"), ("postal_code", "کد پستی"),
    ("email", "ایمیل"), ("website", "وب‌سایت"),
    ("report_note", "یادداشت / توضیح گزارش"),
)


@dataclass
class Organization:
    name: str = ""
    economic_code: str = ""
    national_id: str = ""
    registration_number: str = ""
    phone: str = ""
    mobile: str = ""
    fax: str = ""
    address: str = ""
    postal_code: str = ""
    email: str = ""
    website: str = ""
    report_note: str = ""
    logo: bytes = b""
