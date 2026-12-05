PRODUCT_ID = "samin-afzar.amval"
PRODUCT_NAME = "اموال"
PUBLISHER = "سمین افزار"
VERSION = "1.7.0"
COPYRIGHT = "© ۲۰۲۶ سمین افزار — تمامی حقوق برنامه محفوظ است."


def version_tuple(value):
    import re
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", value):
        raise ValueError("شماره نسخه معتبر نیست.")
    return tuple(int(part) for part in value.split("."))
