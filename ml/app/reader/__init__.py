"""Offline Soil Health Card reader (ADR-0002): OCR on CPU + a label-anchored parser.

The reader only transcribes. It returns the same SoilReportExtraction as the
cloud reader, so normalisation, refusal and dosing are unchanged downstream.
"""
