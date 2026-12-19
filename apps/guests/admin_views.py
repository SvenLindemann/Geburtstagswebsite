from io import BytesIO

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from apps.accounts.roles import can_manage_guests

from . import reporting


def _guard(request):
    if not can_manage_guests(request.user):
        raise PermissionDenied


def _dashboard(request):
    _guard(request)
    context = {**admin.site.each_context(request), "title": "Dashboard", "n": reporting.dashboard_numbers()}
    return render(request, "admin/guests/dashboard.html", context)


def _export(request):
    _guard(request)
    types = reporting.list_types()
    hotel_types = reporting.hotel_list_types()
    defs = {**reporting.all_columns(), **reporting.HOTEL_COLUMNS}
    key = request.GET.get("list") or "guests"
    if key not in types and key not in hotel_types:
        key = "guests"
    if request.GET.get("download"):
        columns = request.GET.getlist("col")
        if key in hotel_types:
            label, header, rows = reporting.build_hotel_rows(key, columns)
        else:
            label, header, rows = reporting.build_rows(key, columns)
        wb = Workbook()
        ws = wb.active
        ws.title = label[:31]
        ws.append(header)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append(row)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for idx, title in enumerate(header, start=1):
            width = max([len(str(title))] + [len(str(r[idx - 1])) for r in rows]) + 2
            ws.column_dimensions[get_column_letter(idx)].width = min(width, 60)
        buf = BytesIO()
        wb.save(buf)
        stamp = timezone.localtime().strftime("%Y-%m-%d_%H%M")
        filename = f"{label.replace(' ', '_')}_{stamp}.xlsx"
        response = HttpResponse(
            buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
    lt = types.get(key) or hotel_types[key]
    context = {
        **admin.site.each_context(request),
        "title": "Listen exportieren",
        "types": [(k, v["label"]) for k, v in list(types.items()) + list(hotel_types.items())],
        "current": key,
        "columns": [(c, defs[c][0], c in lt["default"]) for c in lt["columns"]],
    }
    return render(request, "admin/guests/export.html", context)


dashboard = admin.site.admin_view(_dashboard)
export = admin.site.admin_view(_export)
