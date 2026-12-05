"""ساختار اموال مورد تأیید سازمان استفاده‌کننده."""
ASSET_CLASSES = {
    "movable": "اموال منقول", "immovable": "اموال غیرمنقول", "intangible": "اموال نامشهود",
}
ASSET_GROUPS = {
    "office": ("movable", "ماشین‌های اداری", True),
    "furniture": ("movable", "اثاثیه", True),
    "vehicle": ("movable", "وسایل نقلیه", True),
    "building": ("immovable", "ساختمان و تأسیسات", True),
    "land": ("immovable", "زمین", False),
    "software": ("intangible", "نرم‌افزار", True),
    "rights": ("intangible", "امتیازات و حقوق", False),
    "unclassified": ("", "تعیین نشده (اطلاعات قبلی)", True),
}


def class_label(group):
    return ASSET_CLASSES.get(ASSET_GROUPS[group][0], "تعیین نشده")


def group_label(group):
    return ASSET_GROUPS[group][1]


def is_depreciable(group):
    return ASSET_GROUPS[group][2]
