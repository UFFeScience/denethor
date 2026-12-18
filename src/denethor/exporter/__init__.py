"""Provenance Exporter: from the Provenance Database to W3C PROV documents and provenance graphs.

``lineage``  reads one execution and selects what a lens shows (derivation of a file, one activation, the
             whole execution);
``provdoc``  turns the selection into a PROV document (PROV-N, PROV-JSON and PROV-XML through the ``prov``
             package, plus DOT);
``graph``    lays the same selection out as a drawing and renders it as SVG.
"""
