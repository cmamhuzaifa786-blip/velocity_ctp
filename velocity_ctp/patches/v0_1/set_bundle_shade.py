"""Fabric batch and shade on bundles made before they were stored (from their Cut Receive markers), and the
shade on the rows of existing Packing Lists (from their bundles)."""

from velocity_ctp.cutting.shade import backfill_bundles, backfill_packing_lists


def execute():
	backfill_bundles()
	backfill_packing_lists()
