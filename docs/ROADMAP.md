# Roadmap

AutoSure is growing from a workshop tool into a **CRM for mechanics**: software that brings
customers back, not just software that records jobs.

## Done

**Phase 1: production-ready foundation**
- A real work-order workflow, correct stock and billing rules, and role-based access
- SQLite by default, PostgreSQL supported, 93 automated tests
- Invoice PDF, reports, architecture guide

## Phase 2: CRM features

| Step | Feature | Status |
|---|---|---|
| A1 | **Foundations:** database migrations (Alembic), user management, audit log | ✅ Done |
| A2 | **Service reminders:** next-service date/km per vehicle, set when an order completes; a "due this week" list with one-click WhatsApp messages | Next |
| A3 | **Estimates:** a quote goes to the customer, gets approved or rejected, then becomes a work order | Planned |
| A4 | **Customer 360:** timeline of visits, invoices, notes and follow-up tasks; lifetime value; "not seen in 6 months" list | Planned |
| A5 | **GST-compliant invoices:** GSTIN, HSN/SAC codes, CGST + SGST vs IGST | Planned |
| A6 | Technician job board, parts purchase orders | Later |

## Future: Salesforce edition

A separate Salesforce DX project that rebuilds AutoSure on the Salesforce platform:

| AutoSure | Salesforce |
|---|---|
| Customer | Account / Person Account |
| Vehicle | Asset |
| Work order + lines | WorkOrder / WorkOrderLineItem, workflow enforced by an Apex trigger + service class |
| Services catalogue | Product2 + Pricebook |
| Parts and stock | `Part__c` + Apex stock service |
| Invoices, payments | `Invoice__c`, `Payment__c` |
| Roles | Permission sets |
| Service reminders | Scheduled Flow |
| Screens | Lightning Web Components |
| Tests | Apex tests in GitHub Actions against a scratch org |

The Python services were written so each one maps onto an Apex class, so the business rules
carry over unchanged.
