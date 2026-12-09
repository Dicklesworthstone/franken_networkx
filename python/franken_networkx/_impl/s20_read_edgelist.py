

def read_edgelist(
    path,
    comments="#",
    delimiter=None,
    create_using=None,
    nodetype=None,
    data=True,
    edgetype=None,
    encoding="utf-8",
    *,
    backend=None,
    **backend_kwargs,
):
    """Read a graph from a list of edges.

    Delegates to NetworkX's parser (br-rdedge) so nx-written files round-trip
    and all nx kwargs (``nodetype``, ``create_using``, ``data``, ...) are
    honoured. The Rust-native ``read_edgelist`` only accepts ``(path,)``.
    """
    mode = backend_kwargs.pop("mode", None)
    _validate_backend_dispatch_keywords("read_edgelist", backend, backend_kwargs)
    if mode is not None or _rust_get_compatibility_mode() == "hardened":
        return _read_edgelist_in_mode(
            path,
            mode,
            comments=comments,
            delimiter=delimiter,
            create_using=create_using,
            nodetype=nodetype,
            data=data,
            encoding=encoding,
        )
    if (
        comments == "#"
        and delimiter is None
        and (create_using is None or create_using is Graph)
        and nodetype is None
        and (data is True or data is False)
        and edgetype is None
        and encoding == "utf-8"
        and (isinstance(path, str) or hasattr(path, "__fspath__"))
    ):
        p_str = path if isinstance(path, str) else str(path.__fspath__())
        if not p_str.endswith((".gz", ".bz2")):
            try:
                native = _fnx.read_edgelist_simple(
                    p_str,
                    "data_true" if data is True else "data_false",
                )
                if native is not None:
                    return native
            except Exception:
                pass
        native = _read_edgelist_simple_via_open_file(
            path,
            encoding,
            "data_true" if data is True else "data_false",
        )
        if native is not None:
            return native

    from .readwrite import parse_edgelist as _parse_edgelist

    return _read_decoded_lines_via_open_file(
        path,
        encoding,
        lambda lines: _parse_edgelist(
            lines,
            comments=comments,
            delimiter=delimiter,
            create_using=create_using,
            nodetype=nodetype,
            data=data,
        ),
        keep_str_lines=True,
    )


def _read_decoded_lines_via_open_file(path, encoding, parse, *, keep_str_lines=False):
    """Open ``path`` under the ``open_file`` contract (str/Path/file handle,
    gzip/bz2 by suffix) and feed decoded lines to ``parse``.

    ``keep_str_lines``: a text-mode handle yields str lines, which nx's
    read_edgelist passes through undecoded; its adjlist readers decode every
    line, so they raise on one (br-r37-c1-6luun)."""

    def _read(fobj):
        if keep_str_lines:
            return parse(
                line if isinstance(line, str) else line.decode(encoding) for line in fobj
            )
        return parse(line.decode(encoding) for line in fobj)

    return _open_path_and_call(path, "rb", _read)


def _read_edgelist_simple_via_open_file(path, encoding, mode):
    """Bulk-decode a default edge list and hand one payload to Rust."""

    def _read(fobj):
        return _fnx.parse_edgelist_simple_text(fobj.read().decode(encoding), mode)

    return _open_path_and_call(path, "rb", _read)


def read_adjlist(
    path,
    comments="#",
    delimiter=None,
    create_using=None,
    nodetype=None,
    encoding="utf-8",
    *,
    backend=None,
    **backend_kwargs,
):
    """Read a graph from an adjacency list.

    Read compressed paths and caller-owned streams using the requested
    encoding. Explicit modes apply to graph construction and conversion hooks.
    """
    from .readwrite import _normalize_io_path, parse_adjlist

    mode = backend_kwargs.pop("mode", None)
    _validate_backend_dispatch_keywords("read_adjlist", backend, backend_kwargs)
    plain_schema = (
        comments == "#"
        and delimiter is None
        and (create_using is None or create_using is Graph)
        and nodetype is None
    )

    def parse(lines):
        return parse_adjlist(
            lines, comments=comments, delimiter=delimiter,
            create_using=create_using, nodetype=nodetype,
        )

    effective_mode = mode if mode is not None else _rust_get_compatibility_mode()
    if mode is not None or effective_mode == "hardened":
        with compatibility_mode(effective_mode):
            path = _normalize_io_path(path)
            if plain_schema:
                def read(source):
                    payload = source.read()
                    if isinstance(payload, (bytes, bytearray)):
                        payload = payload.decode(encoding)
                    elif not isinstance(payload, str):
                        raise TypeError("file-like .read() must return str or bytes")
                    # Preserve the native reader's policy and decision records.
                    return _rust_read_adjlist(_io.StringIO(payload))

                return _open_path_and_call(path, "rb", read)
            return _read_decoded_lines_via_open_file(path, encoding, parse)

    path = _normalize_io_path(path)
    if (
        plain_schema
        and encoding == "utf-8"
        and isinstance(path, str)
        and not path.endswith((".gz", ".gzip", ".bz2"))
    ):
        native = _fnx.read_adjlist_simple(path)
        if native is not None:
            return native
    return _read_decoded_lines_via_open_file(path, encoding, parse)


def write_adjlist(G, path, comments="#", delimiter=" ", encoding="utf-8"):
    """Write a graph as an adjacency list.

    br-r37-c1-wadj-parity: previously the simple-graph default path
    used a Rust-native writer that omitted the timestamped comment
    header AND the trailing newline that nx writes. That broke
    byte-level diff parity for tooling that compares snapshots
    across libraries (and could affect line-oriented readers that
    require newline-terminated files). Always delegate to nx for
    byte-exact output. The Rust writer remains available via
    private name for callers that explicitly want the no-header
    variant; the public `write_adjlist` matches nx exactly.
    """
    # br-cc-wadj-genfast: string/tuple-node graphs paid a full _to_nx(G) conversion
    # inside _write_adjlist_via_nx (0.59x vs nx). fnx's generate_adjlist is byte-
    # identical to nx's, and nx.write_adjlist is exactly its header + a write loop
    # over it, so drive that directly and skip the conversion. Int-labelled graphs
    # keep the existing delegated path (already a win). Byte-exact incl. the GMT
    # header (same-second timestamp, as nx's own snapshots are compared).
    if not _edgelist_native_writer_preserves_node_labels(G):
        return _write_adjlist_generate_fast(G, path, comments, delimiter, encoding)
    return _write_adjlist_via_nx(
        G, path, comments=comments, delimiter=delimiter, encoding=encoding
    )


def write_graphml(
    G,
    path,
    encoding="utf-8",
    prettyprint=True,
    infer_numeric_types=False,
    named_key_ids=False,
    edge_id_from_attribute=None,
):
    """Write GraphML with the full attribute and default-metadata contract.

    The delegated writer preserves its backend's byte-level output. Keep
    the existing simple-graph rejection of unsupported attribute values,
    while admitting the numeric scalar types that GraphML can represent.
    """
    return _write_graphml_via_nx(
        G,
        path,
        encoding=encoding,
        prettyprint=prettyprint,
        infer_numeric_types=infer_numeric_types,
        named_key_ids=named_key_ids,
        edge_id_from_attribute=edge_id_from_attribute,
    )


def _validate_graphml_write_attributes(G):
    _GRAPHML_OK_TYPES = (bool, int, float, str)
    if not G.is_multigraph():
        for src_iter in (G.nodes(data=True), G.edges(data=True)):
            for record in src_iter:
                data = record[-1]
                if not isinstance(data, dict):
                    continue
                for value in data.values():
                    if not isinstance(value, _GRAPHML_OK_TYPES):
                        try:
                            _graphml_xml_type(value)
                        except TypeError:
                            raise NetworkXError(
                                f"GraphML writer does not support {type(value)} "
                                f"as data values."
                            ) from None
        _validate_graph_graphml_attrs(getattr(G, "graph", {}))


def _validate_graph_graphml_attrs(graph_attrs):
    if not isinstance(graph_attrs, dict):
        return
    ok = (bool, int, float, str)
    for name, value in graph_attrs.items():
        # Readers always create the default dictionaries, even when empty.
        # The writer consumes these and the graph ID as control metadata,
        # rather than serializing them as ordinary graph attribute values.
        if name in {"id", "node_default", "edge_default"}:
            continue
        if not isinstance(value, ok):
            try:
                _graphml_xml_type(value)
            except TypeError:
                raise NetworkXError(
                    f"GraphML writer does not support {type(value)} as data values."
                ) from None


def _read_xml_payload(path):
    """Read to EOF using the XML readers' path and stream ownership rules."""
    from pathlib import Path

    def read_all(stream):
        # ElementTree accepts read(size)-only streams and keeps reading after
        # short reads. Buffer them the same way before choosing a parser.
        first = stream.read(65536)
        if not first:
            return first
        chunks = [first]
        while True:
            chunk = stream.read(65536)
            if not chunk:
                return first[:0].join(chunks)
            chunks.append(chunk)

    # NetworkX's decorator opens str/Path arguments with suffix decompression.
    # ElementTree opens other non-file-like sources literally, including bytes
    # paths, arbitrary PathLike objects, and file descriptors.
    if not isinstance(path, (str, Path)) and not hasattr(path, "read"):
        with open(path, "rb") as stream:
            return read_all(stream)
    return _open_path_and_call(path, "rb", read_all)


class _GraphMLBufferedInput:
    """Replay the first read while retaining the original recovery protocol."""

    def __init__(self, payload, source):
        stream_type = _io.StringIO if isinstance(payload, str) else _io.BytesIO
        self._replay = stream_type(payload)
        self._source = source

    def read(self, *args, **kwargs):
        stream = self._source if self._replay is None else self._replay
        return stream.read(*args, **kwargs)

    def __getattr__(self, name):
        attribute = getattr(self._source, name)
        if name != "seek":
            return attribute

        def seek(*args, **kwargs):
            result = attribute(*args, **kwargs)
            self._replay = None
            return result

        return seek


def _graphml_recovery_root(payload):
    """Parse a private GraphML tree without normalizing DTDs or CDATA."""
    from xml.parsers import expat
    from xml.etree.ElementTree import ParseError, fromstring

    class UnsupportedRepair(Exception):
        pass

    def reject_xml_rewrite(*args):
        raise UnsupportedRepair

    # ElementTree expands internal entities and turns CDATA into ordinary
    # text. Preserve the parser's original policy for both constructs,
    # including in UTF-16 byte input.
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = reject_xml_rewrite
    parser.StartCdataSectionHandler = reject_xml_rewrite
    try:
        parser.Parse(payload, True)
        root = fromstring(payload)
    except (expat.ExpatError, ParseError, LookupError, UnsupportedRepair):
        return None
    return root if root.tag == "{http://graphml.graphdrawing.org/xmlns}graphml" else None


def _graphml_yfiles_validation_payload(payload):
    """Project recognized drawing records to empty data for policy revalidation."""
    from xml.etree.ElementTree import tostring

    root = _graphml_recovery_root(payload)
    if root is None:
        return None
    ns = "{http://graphml.graphdrawing.org/xmlns}"
    y = "{http://www.yworks.com/xml/graphml}"
    declarations = root.findall(ns + "key")
    keys = {key.get("id"): key for key in declarations}
    if len(keys) != len(declarations):
        return None

    kinds = {
        "node": (
            "nodegraphics",
            {y + t for t in ("ShapeNode", "GenericNode", "ImageNode", "SVGNode")},
            {y + t for t in ("Geometry", "Shape", "NodeLabel", "Fill", "BorderStyle")},
        ),
        "edge": (
            "edgegraphics",
            {y + t for t in ("PolyLineEdge", "SplineEdge", "QuadCurveEdge", "BezierEdge", "ArcEdge")},
            {y + t for t in ("EdgeLabel", "LineStyle", "Arrows", "BendStyle")},
        ),
    }

    def supported(drawing, kind, roots, leaves):
        if drawing.tag not in roots:
            return False
        for item in drawing:
            if item.tag in leaves and not len(item):
                continue
            if kind == "edge" and item.tag == y + "Path" and all(
                point.tag == y + "Point" and not len(point) for point in item
            ):
                continue
            return False
        return True

    changed = False
    for kind, (key_type, roots, leaves) in kinds.items():
        for obj in root.findall(f"{ns}graph/{ns}{kind}"):
            for data in obj.findall(ns + "data"):
                key = keys.get(data.get("key"))
                if (key is None or key.get("for") != kind or key.get("yfiles.type") != key_type
                        or key.get("attr.type", "string") != "string" or not len(data)):
                    continue
                if all(supported(drawing, kind, roots, leaves) for drawing in data):
                    # Keep the data key, owner and all graph structure in the
                    # strict validation input. Decode the original XML later.
                    del data[:]
                    changed = True
    return tostring(root, encoding="utf-8") if changed else None


def _graphml_without_undeclared_data(payload, missing):
    """Omit the undeclared leaf data skipped by native hardened recovery."""
    from itertools import chain
    from xml.etree.ElementTree import tostring

    root = _graphml_recovery_root(payload)
    if root is None:
        return None
    ns = "{http://graphml.graphdrawing.org/xmlns}"
    if any(key.get("id") in missing for key in root.iter(ns + "key")):
        # A later declaration may type an earlier record in the full reader.
        return None
    removed = set()
    graphs = root.findall(ns + "graph")
    while graphs:
        graph = graphs.pop()
        owners = chain((graph,), graph.iterfind(ns + "node"), graph.iterfind(ns + "edge"))
        for owner in owners:
            if owner.tag == ns + "node" and owner.get("yfiles.foldertype") == "group":
                child = owner.find(ns + "graph")
                if child is not None:
                    graphs.append(child)
            for data in owner.findall(ns + "data"):
                key = data.get("key")
                if key in missing:
                    if len(data) or set(data.attrib) != {"key"} or (data.tail or "").strip():
                        return None
                    owner.remove(data)
                    removed.add(key)
    return tostring(root, encoding="utf-8") if removed == missing else None


def _graphml_projection_spans_graphs(payload):
    """Check whether the simple native projection consumed more than one graph."""
    from xml.parsers import expat

    count = 0

    def start(name, attrs):
        nonlocal count
        # Native GraphML recognizes local names even in other namespaces.
        if name.rsplit(":", 1)[-1] == "graph":
            count += 1

    parser = expat.ParserCreate()
    parser.StartElementHandler = start
    try:
        parser.Parse(payload, True)
    except (expat.ExpatError, LookupError, ValueError):
        # The native reader may have retained a partial document.
        pass
    return count > 1


def _graphml_repaired_type_payload(payload, *, value_recoveries=()):
    """Isolate recoverable scalar declarations or values before strict revalidation."""
    from xml.etree.ElementTree import tostring

    root = _graphml_recovery_root(payload)
    if root is None:
        return None
    prefix = "{http://graphml.graphdrawing.org/xmlns}"
    declarations = root.findall(prefix + "key")
    # Nested declarations are outside the complete reader's key registry.
    # Do not let reserialization make an unrelated recovery look repaired.
    if len(declarations) != sum(1 for _ in root.iter(prefix + "key")):
        return None
    scalar_types = {
        "integer", "yfiles", "string", "int", "long", "float", "double", "boolean",
    }
    repaired = False
    for declaration in declarations:
        if (
            not declaration.get("id")
            or not declaration.get("attr.name")
            or declaration.get("yfiles.type") is not None
        ):
            return None
        if declaration.get("attr.type") not in scalar_types:
            declaration.set("attr.type", "string")
            repaired = True
    if repaired:
        # Declaration repair must succeed on its own. An unrelated invalid
        # value or structural defect stays visible during strict revalidation.
        return tostring(root, encoding="utf-8")
    if not value_recoveries:
        return None

    from json import dumps
    from xml.etree.ElementTree import Element

    keys = {key.get("id"): key for key in declarations}
    if len(keys) != len(declarations):
        return None
    # Reserve unresolved IDs too. Adding a private key must never make an
    # unrelated missing-key reference valid.
    occupied = set(keys) | {item.get("key") for item in root.iter()}
    native_types = {"int": "int", "long": "int", "float": "float",
                    "double": "float", "boolean": "boolean"}
    string_keys = {}
    next_id = 0
    for data in root.iter(prefix + "data"):
        key_id = data.get("key")
        key = keys.get(key_id)
        if key is None or len(data) or data.text is None:
            continue
        kind = key.get("attr.type")
        expected = native_types.get(kind)
        if expected is None:
            continue
        # Match the actual native recovery, including its value. Rust debug
        # strings and JSON agree on ordinary text and common escapes. If a
        # literal has different escaping, strict revalidation keeps the
        # existing recovery path. No Python numeric syntax approximation is
        # needed, and valid siblings retain their declared type and default.
        value = data.text
        diagnostic = (
            f"graphml attr parse failed: key={key_id} type={kind} "
            f"expected={expected} value={dumps(value, ensure_ascii=False)}"
        )
        if diagnostic not in value_recoveries:
            continue
        if key_id not in string_keys:
            while (private_id := f"_fnx_recovered_{next_id}") in occupied:
                next_id += 1
            next_id += 1
            occupied.add(private_id)
            string_keys[key_id] = private_id
            attrs = dict(key.attrib, id=private_id)
            attrs["attr.type"] = "string"
            root.insert(0, Element(prefix + "key", attrs))
        data.set("key", string_keys[key_id])
    return tostring(root, encoding="utf-8") if string_keys else None


def _graphml_from_mode_payload(
    payload, *, node_type=str, edge_key_type=int, force_multigraph=False,
    mode=None, parse_string=False,
):
    """Apply native validation/recovery without losing the decoder's options."""
    from .readwrite import _graphml_native_validation_payload

    stream_type = _io.StringIO if isinstance(payload, str) else _io.BytesIO
    graph = _fnx.validate_graphml(
        stream_type(_graphml_native_validation_payload(payload)), mode=mode
    )
    records = graph.decision_records()
    recoveries = {
        record["rationale"] for record in records if record["action"] == "full_validate"
    }
    recovered = bool(recoveries)
    drawing_projection = None
    nested_data = "graphml data contains nested elements (yfiles extensions not supported)"
    undeclared_key = "graphml data key not declared: key="
    if nested_data in recoveries:
        drawing_projection = _graphml_yfiles_validation_payload(payload)
    repaired_payload = None
    if drawing_projection is not None:
        if recoveries == {nested_data}:
            repaired_payload = drawing_projection
    elif recovered and all(reason.startswith(undeclared_key) for reason in recoveries):
        missing = {reason.removeprefix(undeclared_key) for reason in recoveries}
        repaired_payload = _graphml_without_undeclared_data(payload, missing)
    elif recovered:
        only_values = all(reason.startswith("graphml attr parse failed:") for reason in recoveries)
        repaired_payload = _graphml_repaired_type_payload(
            payload, value_recoveries=recoveries if only_values else ()
        )
    if repaired_payload is not None:
        try:
            # Recheck the entire repaired document under the existing strict
            # native policy, including every record outside the edited keys.
            checked = _fnx.validate_graphml(
                _io.BytesIO(repaired_payload), mode="strict"
            )
        except OSError:
            # Other recoveries keep their established policy path below.
            pass
        else:
            if not any(
                record["action"] == "full_validate"
                for record in checked.decision_records()
            ):
                if drawing_projection is None:
                    payload = repaired_payload
                    stream_type = _io.BytesIO
                recovered = False
    if recovered and drawing_projection is not None:
        raise NetworkXNotImplemented(
            "GraphML recovery cannot preserve drawing metadata alongside unresolved repairs"
        )
    if not recovered:
        # Native validation remains authoritative. A clean document still
        # needs the complete key/multigraph/type contract; the simple native
        # report alone cannot preserve parallel edges or lexical edge IDs.
        if parse_string:
            from .readwrite import _parse_graphml_owned

            converted = _parse_graphml_owned(
                payload, node_type=node_type,
                edge_key_type=edge_key_type, force_multigraph=force_multigraph,
            )
        else:
            converted = _read_graphml_owned(
                stream_type(payload), node_type=node_type,
                edge_key_type=edge_key_type, force_multigraph=force_multigraph,
            )
        _fnx.copy_readwrite_policy(graph, converted)
        return converted
    if _graphml_projection_spans_graphs(payload):
        raise NetworkXNotImplemented(
            "GraphML recovery cannot preserve graph boundaries alongside unresolved repairs"
        )
    parallel = any(
        record["rationale"] == "graphml parallel edges require multigraph reconstruction"
        for record in records
    )
    if parallel or force_multigraph or edge_key_type is not int:
        raise NetworkXNotImplemented(
            "GraphML recovery with parallel edges or non-default multigraph/key options "
            "is not supported"
        )
    if node_type is not str:
        mapping = {}
        for node in graph:
            converted_node = node_type(node)
            # Native canonicalization also supports ingestion values that
            # are not legal NetworkX labels. This public API requires keys.
            # Dict insertion, not hash(), preserves the interpreter's
            # mapping-key TypeError wording (including Python 3.14).
            {converted_node: None}
            mapping[node] = converted_node
        # The existing native relabel kernel retains the parser's runtime
        # policy, ledger, attrs and insertion order for non-merging labels.
        converted = graph._native_relabel_copy(mapping)
        if converted is not None:
            graph = converted
        else:
            # GraphML node conversion merges attributes in document order;
            # relabel_nodes instead replaces a colliding node's attributes.
            # Build the typed graph before touching the recovery-policy owner.
            with compatibility_mode(graph.mode):
                converted = type(graph)()
                converted.graph.update(dict(graph.graph))
                converted.add_nodes_from(
                    (mapping[node], attrs) for node, attrs in graph.nodes(data=True)
                )
                for source, target, attrs in graph.edges(data=True):
                    source, target = mapping[source], mapping[target]
                    if converted.has_edge(source, target):
                        raise NetworkXNotImplemented(
                            "GraphML recovery with parallel edges or non-default multigraph/key options "
                            "is not supported"
                        )
                    converted.add_edges_from([(source, target, attrs)])
            # Preserve the original mode and recovery ledger, including when
            # the caller's ambient compatibility mode is different.
            graph.clear()
            _copy_graph_into(converted, graph)
    return graph


def read_graphml(
    path,
    node_type=str,
    edge_key_type=int,
    force_multigraph=False,
    *,
    backend=None,
    **backend_kwargs,
):
    """Read a graph in GraphML format.

    Strict reads share the string parser's native route and option guards.
    Explicit modes and hardened reads use the native recovery policy; typed
    node labels retain that policy and its decision ledger.
    """
    mode = backend_kwargs.pop("mode", None)
    _validate_backend_dispatch_keywords("read_graphml", backend, backend_kwargs)
    if mode is not None or _rust_get_compatibility_mode() == "hardened":
        return _graphml_from_mode_payload(
            _read_xml_payload(path), node_type=node_type,
            edge_key_type=edge_key_type, force_multigraph=force_multigraph,
            mode=mode,
        )
    # Use the same parser for str/Path inputs and caller-owned streams.
    # Its guards retain the full decoder for parallel edges and merging labels.
    # The owned decoder constructs graphs directly, so this cannot recurse.
    # Literal bytes/custom paths retain the original reader: its namespace
    # recovery tries to seek the original source, which is observable on errors.
    from pathlib import Path

    if (
        (node_type is str or node_type is int)
        and edge_key_type is int
        and not force_multigraph
        and (isinstance(path, (str, Path)) or hasattr(path, "read"))
    ):
        def read(source):
            payload = _read_xml_payload(source)
            return _parse_graphml_payload(
                payload, node_type=node_type, parse_string=False, file_source=source
            )

        # Keep owned files open through fallback. NetworkX's missing-namespace
        # recovery seeks the original stream to zero, which can expose a prefix
        # before its initial position or raise on a nonseekable/sized-only stream.
        return _open_path_and_call(path, "rb", read)
    return _read_graphml_owned(
        path,
        node_type=node_type,
        edge_key_type=edge_key_type,
        force_multigraph=force_multigraph,
    )


def write_gml(G, path, stringizer=None):
    """Write a graph in GML format.

    Delegates to NetworkX's writer (br-wgmldr / br-r37-c1-qqvu4)
    so the on-disk format matches nx byte-for-byte: nx assigns
    sequential int IDs starting at 0 and puts the original node
    value in a ``label`` field; the Rust fast path used the raw
    node value as ``id`` which broke cross-library roundtrips.
    """
    return _write_gml_via_nx(G, path, stringizer=stringizer)


def _gml_recovery_requires_complete_values(graph, document):
    """Reject native projection of multigraphs or decoded repeated values.

    Native scalar/nested-map recovery remains supported. Complete document
    trees reveal list/tuple values at any depth; incomplete syntax retains
    its existing bounded recovery and is not promised lossless rich decoding.
    """
    # Native GML retains this declaration as graph metadata, including on
    # incomplete input whose complete grammar cannot be decoded below.
    if graph.graph.get("multigraph"):
        return True

    data = document.get("graph")
    if not isinstance(data, dict):
        return False
    if data.get("multigraph"):
        return True
    values = [
        value for name, value in data.items()
        if name not in ("node", "edge")
    ]
    for category in ("node", "edge"):
        records = data.get(category, ())
        if isinstance(records, dict):
            records = (records,)
        elif not isinstance(records, (list, tuple)):
            continue
        for record in records:
            if isinstance(record, dict):
                values.extend(record.values())
    while values:
        value = values.pop()
        if isinstance(value, (list, tuple)):
            return True
        if isinstance(value, dict):
            values.extend(value.values())
    return False


def _recover_gml_graph(graph, text):
    """Keep complete values when inserting native missing-label defaults suffices."""
    from .readwrite import _GMLDecoder, parse_gml_lines

    lines = text.splitlines(keepends=True)
    edits = []
    try:
        document = _GMLDecoder(text.splitlines(), None).document(missing_label_edits=edits)
    except NetworkXError:
        document = {}
        edits.clear()
    if edits:
        # Keep the original document, including malformed data anywhere else.
        # Group by physical line so a large one-line graph stays linear.
        from itertools import groupby

        for line_number, group in groupby(edits, key=lambda edit: edit[0]):
            line = lines[line_number - 1]
            chunks = []
            start = 0
            for _, column, node_id in group:
                end = column - 1
                chunks.extend((line[start:end], f' label "{node_id}" '))
                start = end
            chunks.append(line[start:])
            lines[line_number - 1] = "".join(chunks)
        repaired = "".join(lines)
        try:
            _rust_read_gml(_io.StringIO(repaired), mode="strict")
        except OSError:
            # Label insertion did not resolve all native policy failures.
            pass
        else:
            converted = parse_gml_lines(repaired.splitlines(), "label", None)
            _fnx.copy_readwrite_policy(graph, converted)
            return converted

    if _gml_recovery_requires_complete_values(graph, document):
        raise NetworkXNotImplemented(
            "GML recovery with multigraphs or repeated attribute values "
            "is not supported for this malformed document"
        )
    return graph


def _read_gml_with_policy(path, *, label, destringizer):
    """Retain complete values around the native default-option policy check."""
    if label != "label" or destringizer is not None:
        # The native reader cannot validate a different label field or user
        # conversions. Match parse_gml: the complete owned parser validates
        # grammar, labels and endpoints, and fails closed on malformed input
        # in either mode. Its graph retains the selected compatibility mode;
        # it does not claim a native read/recovery decision that never ran.
        return _read_gml_owned(path, label=label, destringizer=destringizer)

    from .readwrite import _normalize_io_path

    def read(source):
        payload = source.read()
        if isinstance(payload, str):
            payload = payload.encode("ascii")
        else:
            payload = bytes(payload)
        try:
            text = payload.decode("ascii")
        except UnicodeDecodeError as exc:
            raise NetworkXError("input is not ASCII-encoded") from exc

        # Decode compressed paths before native validation, and consume a
        # caller-owned stream once without closing or seeking it. The native
        # result is a policy carrier for clean input: its simple graph and
        # scalar maps cannot represent parallel edges or repeated GML values.
        graph = _rust_read_gml(_io.BytesIO(payload))
        if any(
            record["action"] == "full_validate"
            for record in graph.decision_records()
        ):
            return _recover_gml_graph(graph, text)
        converted = _read_gml_owned(
            _io.BytesIO(payload), label=label, destringizer=destringizer
        )
        _fnx.copy_readwrite_policy(graph, converted)
        return converted

    return _open_path_and_call(_normalize_io_path(path), "rb", read)


def read_gml(
    path,
    label="label",
    destringizer=None,
    *,
    backend=None,
    **backend_kwargs,
):
    """Read a graph in GML format.

    Decode the complete GML value model directly into native graph storage.
    Explicit strict/hardened modes retain native default-option validation
    and recovery. Custom label/conversion options use the complete owned
    parser and fail closed on malformed input, as parse_gml does. Native
    missing-label recovery preserves multigraphs and repeated values after
    strict revalidation. Other repairs refuse known lossy projections.
    """
    mode = backend_kwargs.pop("mode", None)
    _validate_backend_dispatch_keywords("read_gml", backend, backend_kwargs)
    if mode is not None:
        with compatibility_mode(mode):
            return _read_gml_with_policy(path, label=label, destringizer=destringizer)
    if _rust_get_compatibility_mode() == "hardened":
        return _read_gml_with_policy(path, label=label, destringizer=destringizer)
    return _read_gml_owned(path, label=label, destringizer=destringizer)


def _json_graph_is_private_snapshot(data):
    """Recognize the explicit private envelope without claiming mixed schemas."""
    if not isinstance(data, dict) or "mode" not in data:
        return False
    if "graph" in data or "links" in data:
        return False
    nodes = data.get("nodes")
    if isinstance(nodes, list) and any(isinstance(node, dict) for node in nodes):
        return False
    edges = data.get("edges")
    if isinstance(edges, list) and any(
        isinstance(edge, dict) and ("source" in edge or "target" in edge)
        for edge in edges
    ):
        return False
    return True


def write_json_graph(G, path, *, indent=None):
    """Write a standard node-link JSON document readable by read_json_graph.

    Paths use UTF-8 and may end in .gz, .gzip or .bz2. Caller-owned text and
    binary streams remain open. Node-link field names and JSON value types
    follow node_link_data and Python's json encoder.
    """
    import json

    from .readwrite import _write_bytes

    text = json.dumps(node_link_data(G), ensure_ascii=True, allow_nan=False, indent=indent)
    # Validate before opening a destination. For example, a tuple is a valid
    # node ID, but its JSON array cannot serve as a parallel-edge key.
    _fnx.validate_node_link_json(text)
    _write_bytes(path, text.encode("ascii"))


def read_json_graph(path, *, mode=None):
    """Read standard node-link JSON, preserving all graph types and attributes.

    Both current ``edges`` and historical ``links`` arrays are accepted. The
    original standard document receives native validation before the owned
    node-link constructor rebuilds its complete Python values. Invalid standard
    records and incompatible metadata fail closed in both compatibility modes.
    Explicit private snapshots and malformed JSON syntax retain the native
    reader's existing bounded hardened recovery and decision records.
    Paths may be compressed; caller-owned text or binary streams remain open.
    """
    if mode is not None:
        with compatibility_mode(mode):
            return read_json_graph(path)

    import json

    from .readwrite import _normalize_io_path

    def read(source):
        payload = source.read()
        if isinstance(payload, str):
            text = payload
        elif isinstance(payload, (bytes, bytearray)):
            # Use the same BOM and byte-order detection as json.load. Keep
            # the decoded source text for native validation and recovery.
            text = payload.decode(json.detect_encoding(payload))
        else:
            raise TypeError("file-like .read() must return str or bytes")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return _rust_read_json_graph(_io.StringIO(text))
        if _json_graph_is_private_snapshot(data):
            return _rust_read_json_graph(_io.StringIO(text))

        # Validate the actual input, including every rich record. A converted
        # legacy snapshot would hide types, metadata and parallel edges from
        # the policy owner. Raw native validation does not coerce JSON numbers;
        # reconstruction uses the values decoded above, including large ints.
        policy = _fnx.validate_node_link_json(text)
        converted = node_link_graph(
            data, edges="edges" if "edges" in data else "links"
        )
        _fnx.copy_readwrite_policy(policy, converted)
        return converted

    return _open_path_and_call(_normalize_io_path(path), "rb", read)


def is_semiconnected(G):
    """Returns True if the graph is semiconnected, False otherwise."""
    # For every pair, reachability in at least one direction is invariant.
    root = _reverse_view_root(G)
    if root is not None:
        G = root
    # br-r37-c1-0555d: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    if len(G) == 0:
        raise NetworkXPointlessConcept("Connectivity is undefined for the null graph.")
    return _raw_is_semiconnected(G)


def attracting_components(G):
    """Generates the attracting components in ``G``."""
    # br-r37-c1-0555d: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    # br-r37-c1-64xcg / br-r37-c1-n4j4k: networkx yields the sink components
    # of strongly_connected_components, in its order and as the very sets it
    # built (it walks the condensation's nodes), so each iterates in that
    # algorithm's order; the native kernel only says which components attract.
    attracting = set(_itertools.chain.from_iterable(_raw_attracting_components(G)))
    return (
        component
        for component in strongly_connected_components(G)
        if next(iter(component)) in attracting
    )


def number_attracting_components(G):
    """Returns the number of attracting components in ``G``."""
    # br-r37-c1-0555d: accept nx-typed inputs.
    G = _coerce_arg_to_fnx_graph(G)
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    return _raw_number_attracting_components(G)


def is_attracting_component(G):
    """Returns True if ``G`` consists of a single attracting component."""
    if not G.is_directed():
        raise NetworkXNotImplemented("not implemented for undirected type")
    components = list(attracting_components(G))
    if len(components) == 1:
        return len(components[0]) == len(G)
    return False


def complete_graph(n, create_using=None, *, backend=None, **backend_kwargs):
    """Return the complete graph K_n."""
    _validate_backend_dispatch_keywords("complete_graph", backend, backend_kwargs)
    n, nodes = _nodes_or_number_local(n)
    if create_using is None and isinstance(n, _numbers.Integral):
        return _rust_complete_graph(int(n))

    # br-r37-c1-completelist: a consecutive-int node list [0..k-1] is exactly
    # K_k on the default labels, so route it to the native _rust_complete_graph
    # kernel (the int fast path) — this is the shape lollipop_graph /
    # barbell_graph pass for their (integer-m) bell, and it makes them faster
    # than nx. Byte-identical: complete_graph(list(range(k))) and
    # complete_graph(k) are the same K_k. O(V) check, cheap vs the O(V^2) edges.
    if create_using is None and list(nodes) == list(range(len(nodes))):
        return _rust_complete_graph(len(nodes))

    graph = _classic_graph_from_create_using(create_using)
    _add_nodes_in_order(graph, nodes)
    if len(nodes) > 1:
        edges = _itertools.permutations(nodes, 2) if graph.is_directed() else _combinations(nodes, 2)
        # br-r37-c1-completelist: the non-int / create_using path added the
        # O(V^2) clique edges one at a time (~125k per-edge add_edge PyO3 calls
        # for K500 = ~6x slower than nx, which uses a single G.add_edges_from).
        # Mirror nx: one bulk add_edges_from over the same combinations/
        # permutations stream — byte-identical edge enumeration, hits the native
        # batch path. Fixes complete_graph(list/create_using) and its callers
        # (lollipop_graph, barbell_graph, ...).
        graph.add_edges_from(edges)
    return graph


def cycle_graph(n, create_using=None):
    """Return the cycle graph C_n.

    br-r37-c1-o97vk RESOLVED (generators arc): the kernel's closing
    edge now emits (n-1, 0) LAST like nx's cyclic pairwise — native
    fast path re-enabled for the int/default case (verified
    n=1,2,3,4,5,8,12).
    """
    n_value, nodes = _nodes_or_number_local(n)
    if create_using is None and isinstance(n_value, _numbers.Integral) and n_value >= 0:
        from franken_networkx._fnx import cycle_graph as _rust_cycle_graph

        return _rust_cycle_graph(n_value)
    n = n_value
    graph = _classic_graph_from_create_using(create_using)
    _add_nodes_in_order(graph, nodes)
    if nodes:
        # br-r37-c1-cycbatch (cc): the create_using path emitted edges via a
        # per-edge add_edge loop (~0.39x vs nx on a directed C_n); collect the
        # cyclic pairwise stream + the wrap-around close and commit through ONE
        # add_edges_from (nx itself uses pairwise(nodes, cyclic=True)). The close
        # stays LAST (matches nx order; n=1 -> the (0,0) self-loop).
        edges = list(_itertools.pairwise(nodes))
        edges.append((nodes[-1], nodes[0]))
        graph.add_edges_from(edges)
    return graph


def empty_graph(n=0, create_using=None, default=_NETWORKX_GRAPH_DEFAULT):
    """Return the empty graph with n nodes and zero edges."""
    n, nodes = _nodes_or_number_local(n)
    default_graph_type = _classic_default_graph_type(default)
    if create_using is None and default_graph_type is Graph and isinstance(n, _numbers.Integral):
        return _rust_empty_graph(int(n))

    graph = _classic_graph_from_create_using(create_using, default=default_graph_type)
    _add_nodes_in_order(graph, nodes)
    return graph


def path_graph(n, create_using=None, *, backend=None, **backend_kwargs):
    """Return the path graph P_n."""
    _validate_backend_dispatch_keywords("path_graph", backend, backend_kwargs)
    n, nodes = _nodes_or_number_local(n)
    if create_using is None and isinstance(n, _numbers.Integral):
        return _rust_path_graph(int(n))

    graph = _classic_graph_from_create_using(create_using)
    _add_nodes_in_order(graph, nodes)
    # br-r37-c1-cycbatch (cc): batch the create_using path's pairwise edges
    # through ONE add_edges_from instead of the per-edge add_edge loop
    # (~0.38x vs nx on a directed P_n) — byte-identical edge order.
    graph.add_edges_from(_itertools.pairwise(nodes))
    return graph


def star_graph(n, create_using=None):
    """Return the star graph on n + 1 nodes."""
    n, nodes = _nodes_or_number_local(n)
    if isinstance(n, _numbers.Integral):
        nodes.append(int(n))

    graph = _classic_graph_from_create_using(create_using)
    _add_nodes_in_order(graph, nodes)
    if len(nodes) > 1:
        hub = nodes[0]
        # br-r37-c1-starwheel-bulk: the native _rust_star_graph kernel was ~2x
        # SLOWER than this single bulk add_edges_from (its dual-rep PyGraph
        # construction substrate exceeds the batch path on the n-edge star).
        # Drop it; emit all hub spokes through ONE add_edges_from. Byte-exact:
        # node order [0..n] and edge order ((hub,1),(hub,2),...) match nx.
        graph.add_edges_from((hub, node) for node in nodes[1:])
    if type(graph) is Graph:
        vars(graph)["_fnx_star_shape"] = (graph.nodes_seq, graph.edges_seq, len(nodes))
    return graph


# ---------------------------------------------------------------------------
# Bipartite algorithms — pure Python wrappers over Rust primitives
# ---------------------------------------------------------------------------








# br-r37-c1-bia-removed: ``biadjacency_matrix`` and
# ``from_biadjacency_matrix`` were never exposed at nx top level
# (only via ``nx.bipartite``).  fnx exported them at top level as
# redundant Python re-implementations, masking the AttributeError
# nx raises for drop-in callers writing ``nx.biadjacency_matrix``.
# The functions live exclusively at ``fnx.bipartite.biadjacency_
# matrix`` (which delegates to nx) per nx 3.x layout.  Module
# ``__getattr__`` traps top-level access to the same AttributeError
# nx emits.


def projected_graph(B, nodes, multigraph=False, *, backend=None, **backend_kwargs):
    """Return the projection of a bipartite graph onto one set of nodes.

    Two nodes in the projection are connected if they share a neighbor
    in the original bipartite graph. If multigraph=True, one edge is
    added per shared neighbor (returns MultiGraph).
    """
    _validate_backend_dispatch_keywords("projected_graph", backend, backend_kwargs)
    if B.is_multigraph():
        raise NetworkXError("not defined for multigraphs")

    nodes = list(nodes)
    nak = getattr(B, "_native_adjacency_keys", None)
    if nak is not None and type(B) in (Graph, DiGraph):
        directed = type(B) is DiGraph
        adj = {node: list(nbrs) for node, nbrs in nak()}
        if multigraph:
            pred = {n: set(B.pred[n]) for n in B} if directed else None
            G = MultiDiGraph() if directed else MultiGraph()
            G.graph.update(B.graph)
            G.add_nodes_from((n, B.nodes[n]) for n in nodes)
            for u in nodes:
                au = set(adj[u])
                nbrs2 = {v for nbr in adj[u] for v in adj[nbr] if v != u}
                for n in nbrs2:
                    links = au & (pred[n] if directed else set(adj[n]))
                    for l in links:
                        if not G.has_edge(u, n, l):
                            G.add_edge(u, n, key=l)
            return G
        G = DiGraph() if directed else Graph()
        G.graph.update(B.graph)
        G.add_nodes_from((n, B.nodes[n]) for n in nodes)
        proj_edges = []
        for u in nodes:
            nbrs2 = {v for nbr in adj[u] for v in adj[nbr] if v != u}
            proj_edges.extend((u, n) for n in nbrs2)
        G.add_edges_from(proj_edges)
        return G

    if multigraph:
        G = MultiDiGraph() if B.is_directed() else MultiGraph()
        G.graph.update(B.graph)
        G.add_nodes_from((node, dict(B.nodes[node])) for node in nodes)
        for u in nodes:
            nbrs2 = {v for nbr in B[u] for v in B[nbr] if v != u}
            for v in nbrs2:
                if B.is_directed():
                    links = set(B[u]) & set(B.pred[v])
                else:
                    links = set(B[u]) & set(B[v])
                for link in links:
                    if not G.has_edge(u, v, link):
                        G.add_edge(u, v, key=link)
    else:
        G = DiGraph() if B.is_directed() else Graph()
        G.graph.update(B.graph)
        G.add_nodes_from((node, dict(B.nodes[node])) for node in nodes)
        # br-projected-batch: the projection edge loop reads only the input B
        # (never the result G), and the projected nodes are pre-added above, so
        # the shared-neighbor pairs accumulate in the exact (u, then nbrs2-set
        # iteration) order and commit through a single add_edges_from instead of
        # an O(m) per-edge PyO3 add_edge loop. Edge + node order are unchanged
        # => byte-identical to the per-edge build.
        edges = []
        for u in nodes:
            nbrs2 = {v for nbr in B[u] for v in B[nbr] if v != u}
            edges.extend((u, v) for v in nbrs2)
        G.add_edges_from(edges)

    return G






































# ---------------------------------------------------------------------------
# Community detection — additional algorithms
# ---------------------------------------------------------------------------








# ---------------------------------------------------------------------------
# Graph attribute helpers (high-frequency NetworkX utilities)
# ---------------------------------------------------------------------------


def _edge_attribute_dict(G, edge):
    if G.is_multigraph():
        u, v, key = edge
        try:
            return G[u][v][key]
        except KeyError:
            if G.is_directed():
                raise
            return G[v][u][key]

    u, v = edge
    try:
        return G[u][v]
    except KeyError:
        if G.is_directed():
            raise
        return G[v][u]


def _native_edge_mapping_has_exact_tuple_keys(values, arity):
    """Whether *values* is safe for the native bulk edge-attribute path."""
    return type(values) is dict and all(
        type(edge) is tuple and len(edge) == arity for edge in values
    )


def _attribute_write_has_native_access(G, layer):
    """Keep assigned public providers and custom factories on the live path."""
    if not _adc_has_native_graph_access(G):
        return False
    storage = G.__dict__
    if any(name in storage for name in ("is_directed", "is_multigraph")):
        return False
    if "edges" in storage and storage["edges"] is not storage.get("_fnx_view_edges"):
        return False
    factory = G.node_attr_dict_factory if layer == "node" else G.edge_attr_dict_factory
    return factory is dict


def _clear_attribute_write_cache(G):
    cache = getattr(G, "__networkx_cache__", None)
    if cache:
        cache.clear()


def set_node_attributes(G, values, name=None):
    """Set node attributes from a dictionary, items provider, or scalar.

    Parameters
    ----------
    G : Graph
        The graph to modify in place.
    values : mapping-like or scalar
        With name, per-node values are read through items() and values[node].
        Without name, each yielded attribute mapping is merged into the node.
        A scalar with name is shared by all nodes.
    name : hashable, optional
        Attribute name. Required for per-node scalar values or a broadcast.
    """
    native_graph = _attribute_write_has_native_access(G, "node")
    if type(values) is dict and native_graph:
        # Retain the bulk setters for ordinary inputs. Dict subclasses and
        # arbitrary items() providers must be consumed through their protocol.
        if type(name) is str:
            native = getattr(G, "_native_set_node_attribute_scalar", None)
            if native is not None:
                native(values, name)
                _clear_attribute_write_cache(G)
                return
        elif name is None and all(type(attrs) is dict for attrs in values.values()):
            native = getattr(G, "_native_set_node_attributes_dict", None)
            if native is not None:
                native(values)
                _clear_attribute_write_cache(G)
                return

    if name is not None:
        try:
            for node, _value in values.items():
                try:
                    # The named-node protocol performs a fresh lookup: an
                    # items provider may yield a different value or mutate G.
                    G.nodes[node][name] = values[node]
                except KeyError:
                    pass
        except AttributeError:
            # A missing/failed attribute protocol broadcasts the original
            # object, preserving shared mutable-value identity.
            native = (
                getattr(G, "_native_broadcast_node_attribute", None)
                if type(name) is str and _attribute_write_has_native_access(G, "node")
                else None
            )
            if native is not None:
                native(name, values)
            else:
                for node in G:
                    G.nodes[node][name] = values
    else:
        for node, attrs in values.items():
            try:
                G.nodes[node].update(attrs)
            except KeyError:
                pass
    _clear_attribute_write_cache(G)


def get_node_attributes(G, name, default=None):
    """Return a dictionary of node attributes keyed by node.

    Parameters
    ----------
    G : Graph
        The input graph.
    name : str
        Attribute name.

    Returns
    -------
    dict
        ``{node: value}`` for nodes that have the attribute.
    """
    # br-r37-c1-f1uff: short-circuit on the native graph_has_any_attrs check
    # (~0.08us). When it proves NO node/edge carries a Python-visible attr — the
    # common case for "is this optional attr set?" probes (weight, pos, ...) —
    # the result is trivially empty (default=None) or a uniform default, skipping
    # the per-node attribute-dict materialization tax. Otherwise use nx's single-
    # pass nodes(data=True) comprehension; the old per-node ``G.nodes[node]`` loop
    # did N separate Rust->Python attr-dict reconstructions (~2.4x slower).
    no_attrs = (
        type(G) in (Graph, DiGraph)
        and not _has_networkx_private_storage(G)
        and _fnx.graph_has_any_attrs(G) is False
    )
    if default is None:
        if no_attrs:
            return {}
        return {
            node: attrs[name]
            for node, attrs in G.nodes(data=True)
            if name in attrs
        }
    if no_attrs:
        return {node: default for node in G.nodes()}
    return {node: attrs.get(name, default) for node, attrs in G.nodes(data=True)}


def set_edge_attributes(G, values, name=None):
    """Set edge attributes from a dictionary, items provider, or scalar.

    Parameters
    ----------
    G : Graph
        The graph to modify in place.
    values : mapping-like or scalar
        Mappings identify simple edges by (u, v), or parallel edges by
        (u, v, key). Without name, yielded attribute mappings are merged.
        A scalar with name is shared by all edges.
    name : hashable, optional
        Attribute name. Required for per-edge scalar values or a broadcast.
    """
    native_graph = _attribute_write_has_native_access(G, "edge")
    if native_graph:
        arity = 3 if G.is_multigraph() else 2
        if _native_edge_mapping_has_exact_tuple_keys(values, arity):
            if type(name) is str:
                if arity == 2:
                    native = getattr(G, "_native_set_edge_attribute_scalar", None)
                else:
                    native = getattr(G, "_native_set_edge_attribute_scalar_multi", None)
                if native is not None:
                    native(values, name)
                    _clear_attribute_write_cache(G)
                    return
            elif name is None and arity == 2 and all(
                type(attrs) is dict for attrs in values.values()
            ):
                native = getattr(G, "_native_set_edge_attributes_dict", None)
                if native is not None:
                    native(values)
                    _clear_attribute_write_cache(G)
                    return

    # Bind edge identifiers before entering the per-edge missing-key handler.
    # A malformed edge iterator is an input error, not a missing graph edge.
    if name is not None:
        try:
            if G.is_multigraph():
                for (u, v, key), value in values.items():
                    try:
                        G._adj[u][v][key][name] = value
                    except KeyError:
                        pass
            else:
                for (u, v), value in values.items():
                    try:
                        G._adj[u][v][name] = value
                    except KeyError:
                        pass
        except AttributeError:
            native = (
                getattr(G, "_native_broadcast_edge_attribute", None)
                if type(name) is str
                and _attribute_write_has_native_access(G, "edge")
                and not G.is_multigraph()
                else None
            )
            if native is not None:
                native(name, values)
            else:
                for _, _, attrs in G.edges(data=True):
                    attrs[name] = values
    elif G.is_multigraph():
        for (u, v, key), attrs in values.items():
            try:
                G._adj[u][v][key].update(attrs)
            except KeyError:
                pass
    else:
        for (u, v), attrs in values.items():
            try:
                G._adj[u][v].update(attrs)
            except KeyError:
                pass
    _clear_attribute_write_cache(G)


def get_edge_attributes(G, name, default=None):
    """Return a dictionary of edge attributes keyed by ``(u, v)``.

    Parameters
    ----------
    G : Graph
        The input graph.
    name : str
        Attribute name.

    Returns
    -------
    dict
        ``{(u, v): value}`` for edges that have the attribute.
    """
    # br-r37-c1-f1uff: same native attr-presence short-circuit as
    # get_node_attributes — an absent optional edge attr (weight, capacity, ...)
    # on an attr-free graph resolves to {} without walking edges(data=True).
    if (
        default is None
        and type(G) in (Graph, DiGraph)
        and not _has_networkx_private_storage(G)
        and _fnx.graph_has_any_attrs(G) is False
    ):
        return {}
    # br-r37-c1-w868y: native inner-read fast path for a simple undirected Graph
    # with scalar (int/float/bool) values — avoids the edges(data=True) EdgeView
    # walk (was 0.79x vs nx). Returns None (fall through to the exact walk below)
    # for dirty/mutated graphs, string/non-scalar values (ambiguous py->inner
    # fidelity), and default != None, so nx semantics stay byte-exact.
    if default is None and type(G) is Graph and not _has_networkx_private_storage(G):
        native = _fnx.get_edge_attributes_native(G, name)
        if native is not None:
            return native
    result = {}
    include_missing = default is not None
    if G.is_multigraph():
        for u, v, key, attrs in G.edges(keys=True, data=True):
            if name in attrs:
                result[(u, v, key)] = attrs[name]
            elif include_missing:
                result[(u, v, key)] = default
        return result

    for u, v, attrs in G.edges(data=True):
        if name in attrs:
            result[(u, v)] = attrs[name]
        elif include_missing:
            result[(u, v)] = default
    return result


def create_empty_copy(G, with_data=True):
    """Return an empty copy of *G* (same nodes, no edges).

    Parameters
    ----------
    G : Graph
        The input graph.
    with_data : bool, optional
        If True (default), preserve node attributes.

    Returns
    -------
    H : Graph
        A graph with the same nodes but no edges.
    """
    # br-r37-c1-s8w2p: SubgraphView class can't be empty-constructed.
    H = _concrete_class_for(G)()
    # br-r37-c1-nwejh: feed add_nodes_from a CONCRETE list so its native bulk
    # int-node path can fire — the old NodeView / ``(node, dict(attrs))`` genexpr
    # forms always fell through to the per-node Python add_node loop (the whole
    # cost: ~3x slower than nx). The ``dict(attrs)`` copy was also redundant:
    # add_nodes_from copies attr-dict CONTENTS into a fresh node dict (verified —
    # it never aliases G's dicts). When no node carries attributes (the common
    # case) pass bare keys so the int fast path applies; otherwise pass the
    # (node, attrs) pairs (add_nodes_from snapshots each dict's contents).
    if with_data:
        H.graph.update(dict(G.graph))
        # Bulk-copy keys first, then merge node attrs in one native dict pass.
        # The previous ``add_nodes_from(list(G.nodes(data=True)))`` path fell
        # back to per-node add_node whenever attrs were not losslessly storable
        # in the Rust AttrMap, even though create_empty_copy only needs a shallow
        # Python-visible attr copy.
        native_keys = getattr(G, "_native_node_keys", None)
        if (
            type(G) in (Graph, DiGraph, MultiGraph, MultiDiGraph)
            and native_keys is not None
            and not _has_networkx_private_storage(G)
        ):
            keys = native_keys()
            if keys is not None:
                has_any_attrs = None
                if type(G) in (Graph, DiGraph):
                    try:
                        has_any_attrs = _fnx.graph_has_any_attrs(G)
                    except Exception:
                        has_any_attrs = None
                H.add_nodes_from(keys)
                if has_any_attrs is not False:
                    node_attrs = dict(G.nodes(data=True))
                    if any(node_attrs.values()):
                        set_node_attributes(H, node_attrs)
            else:
                H.add_nodes_from(list(G.nodes(data=True)))
        else:
            H.add_nodes_from(list(G.nodes(data=True)))
    else:
        keys = G._native_node_keys() if type(G) is Graph and not _has_networkx_private_storage(G) else None
        H.add_nodes_from(keys if keys is not None else list(G.nodes()))
    # br-norebuild2: H is already the canonical fnx type from
    # _concrete_class_for(G)(); the _from_nx_graph rebuild was a redundant second
    # full construction of an already-correct fnx graph.
    return H


def number_of_selfloops(G):
    """Return the number of self-loop edges in *G*."""
    if (
        isinstance(G, (Graph, DiGraph, MultiGraph, MultiDiGraph))
        and _has_networkx_private_storage(G)
    ):
        # Views and assigned mappings already expose the authoritative
        # topology. Copying them merely to count loops can recurse through
        # conversion-view edge counts, and discards their live filters.
        if G.is_multigraph():
            return sum(
                len(row[node]) for node, row in G.adj.items() if node in row
            )
        return sum(node in row for node, row in G.adj.items())
    G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-61okz: O(|V|) via has_edge probe when bypass is safe.
    # Was 300x slower than nx because it materialized selfloop_edges
    # tuples just to _count them, and selfloop_edges itself walked the
    # AdjacencyView for every node.
    # br-selfloopnative: native O(|V|) self-loop scan in Rust -- ~14x faster than
    # the per-node has_edge probe (and faster than networkx). Each node has at
    # most one self-loop in a simple graph, so the count is the node count.
    if not G.is_multigraph():
        # br-r37-c1-hkijj: `len(...)` of a node list, NOT the count-returning
        # `_fnx.number_of_selfloops_rust`, and that is deliberate. The count
        # function is exported, unreferenced, and returns identical answers on
        # every class - so replacing this line with it looks like a free cleanup
        # that drops a list materialisation. It would REGRESS DiGraph: it calls
        # `gr.undirected()`, which builds the whole O(|V| + |E|) undirected copy,
        # and that projection was the entire former cost of this function on a
        # DiGraph (~24ms at 3600 edges). `nodes_with_selfloops_rust` grew a
        # directed O(|V|) index scan precisely to avoid it. No test can catch the
        # swap - the outputs are equal - so the guard is this comment plus the
        # routing assertion in tests/python/test_selfloop_count_routing.py.
        try:
            return len(_fnx.nodes_with_selfloops_rust(G))
        except Exception:
            return sum(1 for u in G if G.has_edge(u, u))
    try:
        return _fnx.multigraph_number_of_selfloops_rust(G)
    except Exception:
        pass
    return sum(1 for _ in selfloop_edges(G))


def selfloop_edges(G, data=False, keys=False, default=None):
    """Return an iterator over self-loop edges.

    Parameters
    ----------
    G : Graph
        The input graph.
    data : string or bool, optional
        Return self-loop edges as ``(u, u)`` tuples when ``False``, or include
        edge data when ``True`` or an attribute value when set to a string.
    keys : bool, optional
        If True, include edge keys for multigraphs.
    default : Any, optional
        Default attribute value used when ``data`` names a missing attribute.

    Returns
    -------
    iterator
        _Iterator over self-loop edges.
    """
    logical_storage = _has_networkx_private_storage(G)
    if not logical_storage:
        G = _coerce_arg_to_fnx_graph(G)
    if G.is_multigraph() and not logical_storage:
        native_edges = getattr(G, "_native_selfloop_edges", None)
        if native_edges is not None:
            try:
                return native_edges(data, keys=keys, default=default)
            except Exception:
                pass
    elif data is True and not logical_storage:
        # br-r37-c1-slgraph (cc): native simple-Graph path for data=True ONLY. The
        # old `G[n]`/`nbrs[n]` per-self-loop-node AtlasView machinery made
        # selfloop_edges(data=True) 0.16x vs nx; the native binding emits the tuples
        # directly, handing out the LIVE attr dict so mutations persist. data=False
        # keeps its faster generator fast path below (native was ~6% slower there);
        # data="<attr>" keeps the Python value path.
        native_edges = getattr(G, "_native_selfloop_edges", None)
        if native_edges is not None:
            try:
                result = native_edges(data, default=default)
                if result is not None:
                    return result
            except Exception:
                pass
    # br-r37-c1-61okz: bypass AdjacencyView for the common case —
    # direct ``has_edge(u, u)`` probe per node skips the AtlasView
    # materialization that the original ``G.adj[node]`` walk did
    # (300-420x slower than nx). Bench on BA500: has_edge-per-node
    # is ~3x faster than raw_nbrs-per-node and ~4x faster than the
    # original AdjacencyView walk.
    _raw_nbrs = None if logical_storage else _raw_neighbors_dispatch(G)

    def adjacency_entries():
        # br-r37-c1-nodekeys: find the self-loop nodes in node-iteration order,
        # then yield (node, G[node]) — G[node] is the native O(deg) row;
        # G.adj[node] re-materialises the whole (Multi)AdjacencyView per access
        # (data/keys forms TIMED OUT on a MultiGraph). For SIMPLE graphs the
        # native nodes_with_selfloops_rust scan is fast; for MULTIGRAPHS it is
        # slow/wrong (~29ms), so probe has_edge(n, n) (native O(1)) over the
        # bulk node-key list instead.
        if logical_storage:
            for node, row in G.adj.items():
                if node in row:
                    yield node, row
            return
        if not G.is_multigraph():
            try:
                sl_nodes = list(_fnx.nodes_with_selfloops_rust(G))
            except Exception:
                sl_nodes = [n for n in G if G.has_edge(n, n)]
        else:
            # br-r37-c1-selfloopmulti (cc): native rust self-loop-node scan instead
            # of the O(N) per-node has_edge(n, n) PyO3 probe (multigraph was ~0.05x).
            native_sl = getattr(G, "_native_selfloop_nodes", None)
            if native_sl is not None:
                sl_nodes = native_sl()
            else:
                native_keys = getattr(G, "_native_node_keys", None)
                source = native_keys() if native_keys is not None else G
                sl_nodes = [n for n in source if G.has_edge(n, n)]
        for node in sl_nodes:
            yield node, G[node]

    # br-r37-c1-61okz: simplest case (data=False, keys=False,
    # non-multigraph) — yield ``(n, n)`` tuples via direct has_edge
    # probe. Skips the AtlasView materialization entirely.
    if data is False and keys is False and _raw_nbrs is not None and not G.is_multigraph():
        # br-selfloopnative: native node scan (node-iteration order) instead of a
        # per-node has_edge probe.
        try:
            return ((n, n) for n in _fnx.nodes_with_selfloops_rust(G))
        except Exception:
            return ((n, n) for n in G if G.has_edge(n, n))

    if data is True:
        if G.is_multigraph():
            if keys is True:
                return (
                    (n, n, key, attrs)
                    for n, nbrs in adjacency_entries()
                    for key, attrs in nbrs[n].items()
                )
            return (
                (n, n, attrs)
                for n, nbrs in adjacency_entries()
                for attrs in nbrs[n].values()
            )
        return ((n, n, nbrs[n]) for n, nbrs in adjacency_entries())

    if data is not False:
        if G.is_multigraph():
            if keys is True:
                return (
                    (n, n, key, attrs.get(data, default))
                    for n, nbrs in adjacency_entries()
                    for key, attrs in nbrs[n].items()
                )
            return (
                (n, n, attrs.get(data, default))
                for n, nbrs in adjacency_entries()
                for attrs in nbrs[n].values()
            )
        return (
            (n, n, nbrs[n].get(data, default))
            for n, nbrs in adjacency_entries()
        )

    if G.is_multigraph():
        if keys is True:
            return (
                (n, n, key)
                for n, nbrs in adjacency_entries()
                for key in nbrs[n]
            )
        return (
            (n, n)
            for n, nbrs in adjacency_entries()
            for _ in range(len(nbrs[n]))
        )
    return ((n, n) for n, nbrs in adjacency_entries())


def nodes_with_selfloops(G):
    """Return nodes that have self-loops."""
    # br-selfloopnative: native scan -- preserves networkx's node-iteration order
    # (verified) and is much faster than walking the AdjacencyView.
    if not _has_networkx_private_storage(G):
        G = _coerce_arg_to_fnx_graph(G)
    # br-r37-c1-oz595: a generator, as nx's (n for n, nbrs in G._adj.items()
    # if n in nbrs) is, scanning when first advanced rather than at the call.
    return _selfloop_nodes_gen(G)


def _selfloop_nodes_gen(G):
    if _has_networkx_private_storage(G):
        yield from (node for node in G.adj if node in G.adj[node])
        return
    # br-r37-c1-mgselfloopnodes (cc): nodes_with_selfloops_rust raises on
    # multigraphs, so MG/MDG fell to the `node in G.adj[node]` generator that
    # materializes a per-node AdjacencyView (~1175x slower than nx). Route
    # multigraphs to the native _native_selfloop_nodes scan instead (node-order-
    # exact, same as selfloop_edges); simple graphs keep nodes_with_selfloops_rust.
    nodes = None
    if G.is_multigraph():
        nsl = getattr(G, "_native_selfloop_nodes", None)
        if nsl is not None:
            try:
                nodes = nsl()
            except Exception:
                nodes = None
    if nodes is None:
        try:
            nodes = _fnx.nodes_with_selfloops_rust(G)
        except Exception:
            nodes = None
    if nodes is None:
        yield from (node for node in G.adj if node in G.adj[node])
    else:
        yield from nodes


def all_neighbors(graph, node):
    """Return all neighbors of *node* in *graph* (predecessors + successors on DiGraph).

    First parameter named ``graph`` to match networkx's public signature.
    For undirected graphs, equivalent to ``graph.neighbors(node)``.
    For directed graphs, returns predecessors followed by successors.
    """
    if graph.is_directed():
        return _itertools.chain(graph.predecessors(node), graph.successors(node))
    return graph.neighbors(node)


def is_path(G, path):
    """Return whether or not the specified path exists in *G*."""
    if type(G) in (Graph, DiGraph, MultiGraph, MultiDiGraph) and not _has_networkx_private_storage(G):
        try:
            return _fnx.path_exists_rust(G, path)
        except (KeyError, TypeError):
            return False
    try:
        return all(nbr in G[node] for node, nbr in _itertools.pairwise(path))
    except (KeyError, TypeError):
        return False


def path_weight(G, path, weight):
    """Return the total cost associated with *path* using edge attribute *weight*."""
    if not is_path(G, path):
        raise NetworkXNoPath("path does not exist")

    # br-r37-c1-ykqs0: native single-call summation for simple, clean graphs —
    # avoids the per-step ``G[node]`` AtlasView/row-keydict build (the profiled
    # ~0.27x bottleneck). Returns None (fall through to the exact Python loop
    # below) for multigraphs, mutated/unsynced edge dicts, and missing/
    # non-numeric weights, so the fallback preserves byte-exact nx semantics.
    if type(G) in (Graph, DiGraph) and not _has_networkx_private_storage(G):
        native = _fnx.path_weight_rust(G, path, weight)
        if native is not None:
            return native

    cost = 0
    if G.is_multigraph():
        for node, nbr in _itertools.pairwise(path):
            cost += min(attrs[weight] for attrs in G[node][nbr].values())
        return cost

    for node, nbr in _itertools.pairwise(path):
        cost += G[node][nbr][weight]
    return cost


def _graph_helper_can_batch(graph, nodes, attrs):
    """Keep the fresh-graph batch for passive, valid node sequences."""
    graph_type = type(graph)
    if type(nodes) not in (list, tuple) or len(nodes) < 2:
        return False
    if graph_type not in _RAW_ADD_NODE_BY_CLASS or _has_networkx_private_storage(graph):
        return False
    if (
        getattr(graph.add_node, "__func__", None) is not _RAW_ADD_NODE_BY_CLASS[graph_type]
        or getattr(graph.add_edges_from, "__func__", None)
        is not _RAW_ADD_EDGES_FROM_BY_CLASS[graph_type]
        or graph.node_attr_dict_factory is not dict
        or graph.edge_attr_dict_factory is not dict
        or not _multigraph_import_plain_attrs(attrs)
    ):
        return False
    return all(node is not None and _is_plain_immutable_label(node) for node in nodes)


def add_path(G_to_add_to, nodes_for_path, **attr):
    """Add a path of edges to *G*."""
    if _graph_helper_can_batch(G_to_add_to, nodes_for_path, attr):
        G_to_add_to.add_edges_from(_itertools.pairwise(nodes_for_path), **attr)
        return
    nodes = iter(nodes_for_path)
    try:
        first = next(nodes)
    except StopIteration:
        return
    G_to_add_to.add_node(first)
    # An input iterator may inspect the graph or fail midway. Add each accepted
    # edge before pulling the next node, preserving the successful prefix.
    G_to_add_to.add_edges_from(
        _itertools.pairwise(_itertools.chain((first,), nodes)), **attr
    )


def add_cycle(G_to_add_to, nodes_for_cycle, **attr):
    """Add a cycle of edges to *G*."""
    if _graph_helper_can_batch(G_to_add_to, nodes_for_cycle, attr):
        edges = list(_itertools.pairwise(nodes_for_cycle))
        edges.append((nodes_for_cycle[-1], nodes_for_cycle[0]))
        G_to_add_to.add_edges_from(edges, **attr)
        return
    nodes = iter(nodes_for_cycle)
    try:
        first = next(nodes)
    except StopIteration:
        return
    G_to_add_to.add_node(first)
    G_to_add_to.add_edges_from(
        _itertools.pairwise(_itertools.chain((first,), nodes, (first,))), **attr
    )


def add_star(G_to_add_to, nodes_for_star, **attr):
    """Add a star of edges to *G* (first node is the center)."""
    if _graph_helper_can_batch(G_to_add_to, nodes_for_star, attr):
        center = nodes_for_star[0]
        G_to_add_to.add_edges_from(
            ((center, spoke) for spoke in nodes_for_star[1:]), **attr
        )
        return
    nodes = iter(nodes_for_star)
    try:
        center = next(nodes)
    except StopIteration:
        return
    G_to_add_to.add_node(center)
    G_to_add_to.add_edges_from(((center, spoke) for spoke in nodes), **attr)


def _validate_product_graph_types(G, H, *, allow_directed=True, allow_multigraph=True):
    if G.is_directed() != H.is_directed():
        raise NetworkXError("G and H must be both directed or both undirected")
    if G.is_directed() and not allow_directed:
        raise NetworkXNotImplemented("not implemented for directed type")
    if (G.is_multigraph() or H.is_multigraph()) and not allow_multigraph:
        raise NetworkXNotImplemented("not implemented for multigraph type")


def _product_factors(G, H):
    """The factors a product builds from: a view materialised, as every native
    call site takes it (br-r37-c1-45koy). The edge-attribute product kernels
    take exact classes only, so a subgraph view with edge attributes took the
    O(product) Python build - lexicographic_product 0.45-0.54x networkx - for
    want of an O(factor) copy."""
    return _coerce_arg_to_fnx_graph(G), _coerce_arg_to_fnx_graph(H)


def _product_uses_live_factors(G, H):
    """Keep observable factor providers out of the native snapshot route.

    Pairing node and edge attributes calls their mappings' ``get`` methods.
    Those calls can change a later product layer, so neither conversion nor
    an attribute preflight may consume them before product construction.
    Plain concrete factors retain the existing native kernels.
    """
    for graph in (G, H):
        if _weighted_query_uses_live_python_rows(graph, None):
            return True
        if type(graph) in _CONCRETE_FNX_GRAPH_TYPES:
            storage = vars(graph)
            if graph.node_attr_dict_factory is not dict or any(
                name in storage for name in (
                    "is_directed", "is_multigraph", "nbunch_iter", "adjacency",
                    "number_of_nodes", "number_of_edges", "neighbors",
                )
            ):
                return True
            if any(
                name in storage and storage[name] is not storage.get("_fnx_view_" + name)
                for name in ("nodes", "edges", "adj")
            ):
                return True
        # A custom attribute key can execute user code while the paired
        # dictionary is built. Inspect its type without hashing it again.
        for attrs in graph.nodes.values():
            if not _attr_dict_has_plain_reads(attrs):
                return True
            if any(type(key) not in (str, int, float, bool, type(None)) for key in attrs):
                return True
    return False


def _product_from_live_factors(G, H, *, kind):
    """Construct product layers while retaining the caller's live factors.

    The initial node product snapshots its label pools. Edge layers stream
    their factors anew: attribute readers can affect later edges, and invalid
    concurrent changes keep the source iterator's exception. Product
    dictionaries are fresh shallow copies and graph metadata is not inherited.
    """
    result = _product_graph_class(G, H)()
    g_multi, h_multi = G.is_multigraph(), H.is_multigraph()
    multi = result.is_multigraph()

    result.add_nodes_from(
        ((g, h), _product_node_attrs(G.nodes[g], H.nodes[h]))
        for g, h in _itertools.product(G, H)
    )

    def factor_edges(graph, multigraph):
        if multigraph:
            yield from graph.edges(keys=True, data=True)
        else:
            for u, v, attrs in graph.edges(data=True):
                yield u, v, None, attrs

    def edge_record(u, v, key, attrs):
        return (u, v, key, attrs) if multi else (u, v, attrs)

    def left_layer():
        for u, v, key, attrs in factor_edges(G, g_multi):
            for h in H:
                yield edge_record((u, h), (v, h), key, attrs)

    def right_layer():
        for g in G:
            for u, v, key, attrs in factor_edges(H, h_multi):
                yield edge_record((g, u), (g, v), key, attrs)

    def tensor_layer(reverse):
        for gu, gv, gkey, gattrs in factor_edges(G, g_multi):
            if reverse:
                gu, gv = gv, gu
            for hu, hv, hkey, hattrs in factor_edges(H, h_multi):
                yield edge_record(
                    (gu, hu), (gv, hv),
                    _cross_product_edge_key(g_multi, h_multi, gkey, hkey),
                    _paired_edge_attrs(gattrs, hattrs),
                )

    def lexicographic_layer():
        for u, v, key, attrs in factor_edges(G, g_multi):
            for hu in H:
                for hv in H:
                    yield edge_record((u, hu), (v, hv), key, attrs)

    if kind == "cartesian":
        result.add_edges_from(left_layer())
        result.add_edges_from(right_layer())
    elif kind == "lexicographic":
        result.add_edges_from(lexicographic_layer())
        result.add_edges_from(right_layer())
    else:
        if kind == "strong":
            result.add_edges_from(right_layer())
            result.add_edges_from(left_layer())
        result.add_edges_from(tensor_layer(False))
        if not G.is_directed():
            result.add_edges_from(tensor_layer(True))
    return result


def _product_graph_class(G, H):
    if G.is_directed():
        return MultiDiGraph if (G.is_multigraph() or H.is_multigraph()) else DiGraph
    return MultiGraph if (G.is_multigraph() or H.is_multigraph()) else Graph


def _product_node_attrs(g_attrs, h_attrs):
    merged = {}
    for key in set(g_attrs) | set(h_attrs):
        merged[key] = (g_attrs.get(key), h_attrs.get(key))
    return merged


def _paired_edge_attrs(g_attrs, h_attrs):
    merged = {}
    for key in set(g_attrs) | set(h_attrs):
        merged[key] = (g_attrs.get(key), h_attrs.get(key))
    return merged


def _cross_product_edge_key(g_is_multigraph, h_is_multigraph, g_key, h_key):
    if g_is_multigraph and h_is_multigraph:
        return (g_key, h_key)
    if g_is_multigraph:
        return g_key
    if h_is_multigraph:
        return h_key
    return None


def _graph_has_any_attrs(G):
    """True if any node or edge of *G* carries a non-empty attribute dict."""
    if (
        _native_graph_has_any_attrs is not None
        and not G.is_multigraph()
        and not _has_networkx_private_storage(G)
    ):
        try:
            native = _native_graph_has_any_attrs(G)
        except Exception:
            native = None
        if native is not None:
            return bool(native)

    if any(d for _n, d in G.nodes(data=True)):
        return True
    if G.is_multigraph():
        return any(d for *_e, d in G.edges(keys=True, data=True))
    return any(d for *_e, d in G.edges(data=True))


def _graph_has_any_edge_attrs(G):
    """True if any edge of *G* carries a non-empty attribute dict."""
    if not G.is_multigraph() and not _has_networkx_private_storage(G):
        try:
            r = _fnx.graph_has_any_edge_attrs(G)
        except Exception:
            r = None
        if r is not None:
            return bool(r)
        return any(d for *_e, d in G.edges(data=True))
    if G.is_multigraph():
        return any(d for *_e, d in G.edges(keys=True, data=True))
    return any(d for *_e, d in G.edges(data=True))


def _graph_has_any_node_attrs(G):
    """True if any node of *G* carries a non-empty attribute dict."""
    return any(d for _n, d in G.nodes(data=True))


def _native_graph_product(G, H, *, kind="cartesian"):
    """br-r37-c1-prodnative: native product fast path, or None to fall back.

    ``kind`` is one of ``cartesian`` / ``tensor`` / ``strong`` /
    ``lexicographic`` (br-r37-c1-prodstronglex). Gated to the case the native
    kernel reproduces exactly: simple (non-multi) graphs of matching
    directedness, with no node/edge attributes to pair. SELF-LOOPS ARE NOW
    HANDLED (br-r37-c1-prodself): the kernel enumerates each factor's edges with
    ``v >= u`` so self-loop pairs are included, and the simple-graph
    ``extend_edges_unrecorded`` inherently de-duplicates the tensor/lexicographic
    double-push of a self-loop-induced product edge (a simple Graph cannot hold a
    parallel edge), so the edge SET matches nx's idempotent ``add_edge``
    construction — even a handful of incidental self-loops no longer drops the
    whole product to the ~4x-slower Python path. Result node tuples and the
    empty-attr edge set are identical to the Python construction; only the build
    path (and insertion order, which the product parity tests canonicalise away)
    differs.

    br-r37-c1-prodnodeattr (cc): the product edge set depends ONLY on adjacency, not
    on attrs, so the kernel builds it correctly whether or not the factors carry
    NODE attrs. EDGE attrs still force the Python fallback (the kernel can't pair
    them), but node attrs are simply painted onto the structurally-correct native
    result with one add_nodes_from batch afterward — O(V_G*V_H) node paints, far
    cheaper than the O(E_product) Python edge loop. So a node-attributed (edge-attr-
    free) product goes native (~0.88x vs nx) instead of falling all the way back to
    the batch (~0.33x). Byte-identical: the paired node attrs equal
    _product_node_attrs and the edge set is the same canonical set the parity tests
    already accept for the no-attr native path.
    """
    if _has_networkx_private_storage(G) or _has_networkx_private_storage(H):
        return None
    if G.is_multigraph() or H.is_multigraph():
        # br-r37-c1-mg-product-native-kernel-9fe9f: Cartesian products of two
        # like-kind multigraphs can keep their inherited keyed-edge structure
        # native. The extension itself declines public-key/display-remap cases;
        # every other multigraph product retains the Python construction below.
        if not (kind == "cartesian" and G.is_multigraph() and H.is_multigraph()):
            return None
    if G.is_directed() != H.is_directed():
        return None
    if _graph_has_any_edge_attrs(G) or _graph_has_any_edge_attrs(H):
        return None
    fast = {
        "cartesian": _fnx.cartesian_product_fast,
        "tensor": _fnx.tensor_product_fast,
        "strong": _fnx.strong_product_fast,
        "lexicographic": _fnx.lexicographic_product_fast,
    }[kind]
    result = fast(G, H)
    if result is not None and (
        _graph_has_any_node_attrs(G) or _graph_has_any_node_attrs(H)
    ):
        # Paint paired node attrs onto the native (empty-attr) product nodes.
        result.add_nodes_from(
            ((g, h), _product_node_attrs(dict(g_attrs), dict(h_attrs)))
            for g, g_attrs in G.nodes(data=True)
            for h, h_attrs in H.nodes(data=True)
        )
    return result


def _product_edge_attrs_kwarg_safe(G, H):
    """br-prodfast (bt): True iff every edge-attribute key in G and H is a ``str``
    other than ``'key'`` — so the multigraph product loops can use the direct
    ``P.add_edge(n1, n2, key=k, **attrs)`` instead of the
    ``P.add_edges_from([(n1, n2, k, dict(attrs))])`` form. That list form exists
    ONLY to dodge the ``key=`` kwarg collision when an attr is named 'key', but it
    pays the full add_edges_from wrapper + three native batch-attempts (all bail on
    a single tuple-node edge) PER EDGE — pathological over the O(E_G x E_H) product
    edge set (multigraph tensor_product was 0.13x vs nx). ``_paired_edge_attrs``
    only UNIONs G/H attr keys (no renaming), so scanning the source graphs covers
    every product edge's keys."""
    for _g in (G, H):
        for _e in _g.edges(data=True):
            for _k in _e[-1]:
                if type(_k) is not str or _k == "key":
                    return False
    return True


def _product_add_keyed_edge(P, n1, n2, key, attrs, attr_safe):
    if attr_safe:
        P.add_edge(n1, n2, key=key, **attrs)
    else:
        P.add_edges_from([(n1, n2, key, dict(attrs))])
