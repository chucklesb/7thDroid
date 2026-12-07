"""NRBF: the .NET `BinaryFormatter` stream format (MS-NRBF).

7th Heaven writes `.7thWrapperProfile` with `BinaryFormatter`; AppWrapper reads and deletes it.
This module understands the subset the runtime profile uses and writes the same graphs.

The reader returns a generic object graph: `NrbfObject` for classes, `NrbfArray` for arrays and
Python values for primitives. Type names stay as the stream has them (the assembly-qualified name
is `NrbfObject.full_name`); `runtime.py` gives the graph meaning.
"""

import struct
from decimal import Decimal


class NrbfError(Exception):
    pass


# MS-NRBF BinaryTypeEnum
PRIMITIVE = 0
STRING = 1
OBJECT = 2
SYSTEM_CLASS = 3
CLASS = 4
OBJECT_ARRAY = 5
STRING_ARRAY = 6
PRIMITIVE_ARRAY = 7

# .NET's wire PrimitiveTypeEnum (InternalPrimitiveTypeE): 1-based, unlike the MS-NRBF table
BOOLEAN = 1
BYTE = 2
CHAR = 3
DECIMAL = 5
DOUBLE = 6
INT16 = 7
INT32 = 8
INT64 = 9
SBYTE = 10
SINGLE = 11
TIMESPAN = 12
DATETIME = 13
UINT16 = 14
UINT32 = 15
UINT64 = 16
NULL = 17
STRING_PRIMITIVE = 18
CURRENCY = 4

_PRIMITIVE_FORMATS = {
    BOOLEAN: "<?",
    BYTE: "<B",
    CHAR: "<H",
    DOUBLE: "<d",
    INT16: "<h",
    INT32: "<i",
    INT64: "<q",
    SBYTE: "<b",
    SINGLE: "<f",
    TIMESPAN: "<q",
    DATETIME: "<q",
    UINT16: "<H",
    UINT32: "<I",
    UINT64: "<Q",
}

_END = object()


class MemberType:
    """One member's declared type, as MemberTypeInfo stores it."""

    def __init__(self, binary_type, primitive=None, name=None, library=None):
        self.binary_type = binary_type
        self.primitive = primitive
        self.name = name
        self.library = library

    def __repr__(self):
        return "MemberType(%r, primitive=%r, name=%r, library=%r)" % (
            self.binary_type, self.primitive, self.name, self.library)


def primitive_type(primitive):
    return MemberType(PRIMITIVE, primitive=primitive)


def string_type():
    return MemberType(STRING)


def object_type():
    return MemberType(OBJECT)


def system_class_type(name):
    """A framework class: the name is written without an assembly."""
    return MemberType(SYSTEM_CLASS, name=name)


def class_type(name, library):
    """A class from a library: the library name is written as a library id."""
    return MemberType(CLASS, name=name, library=library)


def object_array_type():
    return MemberType(OBJECT_ARRAY)


def string_array_type():
    return MemberType(STRING_ARRAY)


def primitive_array_type(primitive):
    return MemberType(PRIMITIVE_ARRAY, primitive=primitive)


class NrbfObject:
    """A serialized class or struct."""

    def __init__(self, name, members=(), member_types=None, library=None, object_id=None,
                 value_type=False, system=False):
        self.name = name
        self.library = library
        self.members = list(members)
        self.member_types = list(member_types) if member_types is not None else None
        self.object_id = object_id
        self.value_type = value_type
        # Framework classes are written as SystemClass records (no library).
        self.system = system

    @property
    def full_name(self):
        if self.library and "," not in self.name:
            return "%s, %s" % (self.name, self.library)
        return self.name

    def get(self, name, default=None):
        for key, value in self.members:
            if key == name:
                return value
        return default

    def __getitem__(self, name):
        for key, value in self.members:
            if key == name:
                return value
        raise KeyError(name)

    def __repr__(self):
        return "<%s %d members>" % (self.full_name, len(self.members))


class NrbfReference:
    """A MemberReference that may point at an object written later in the stream."""

    def __init__(self, object_id):
        self.object_id = object_id

    def __repr__(self):
        return "<ref %d>" % self.object_id


class NrbfArray:
    """A serialized array. `kind` is "single" or "binary"."""

    def __init__(self, values, element_type=None, object_id=None, rank=1,
                 lengths=None, lower_bounds=None, kind="single"):
        self.values = list(values)
        self.element_type = element_type
        self.object_id = object_id
        self.rank = rank
        self.lengths = list(lengths) if lengths is not None else None
        self.lower_bounds = list(lower_bounds) if lower_bounds is not None else None
        self.kind = kind

    def __len__(self):
        return len(self.values)

    def __iter__(self):
        return iter(self.values)

    def __getitem__(self, index):
        return self.values[index]

    def __repr__(self):
        return "<array %d>" % len(self.values)


class _Reader:
    def __init__(self, data):
        self.data = bytes(data)
        self.pos = 0
        self.libraries = {}
        self.objects = {}
        self.class_defs = {}
        self.root_id = None

    # ---- primitives ---------------------------------------------------------------------

    def _take(self, count):
        end = self.pos + count
        if end > len(self.data):
            raise NrbfError("truncated stream at byte %d (needed %d more)" % (
                self.pos, end - len(self.data)))
        chunk = self.data[self.pos:end]
        self.pos = end
        return chunk

    def byte(self):
        return struct.unpack("<B", self._take(1))[0]

    def int32(self):
        return struct.unpack("<i", self._take(4))[0]

    def _7bit_int(self):
        result = 0
        shift = 0
        while True:
            byte = self.byte()
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return result
            shift += 7
            if shift > 35:
                raise NrbfError("invalid 7-bit encoded length at byte %d" % self.pos)

    def string(self):
        length = self._7bit_int()
        if length == 0xFFFFFFFF:
            return None
        return self._take(length).decode("utf-8", "surrogatepass")

    def primitive(self, primitive):
        if primitive == NULL:
            return None
        if primitive == DECIMAL:
            chunks = struct.unpack("<iiii", self._take(16))
            return _decimal_from_bits(*chunks)
        fmt = _PRIMITIVE_FORMATS.get(primitive)
        if fmt is None:
            raise NrbfError("unsupported primitive type %d" % primitive)
        return struct.unpack(fmt, self._take(struct.calcsize(fmt)))[0]

    # ---- records ------------------------------------------------------------------------

    def read(self):
        while True:
            record = self.record()
            if record is _END:
                break
        if self.root_id is None:
            raise NrbfError("the stream has no SerializationHeaderRecord")
        if self.root_id not in self.objects:
            raise NrbfError("the stream has no root object %d" % self.root_id)
        return self._resolve(self.objects[self.root_id], set())

    def _resolve(self, value, seen):
        """Replace MemberReference placeholders once the whole stream is read."""
        if isinstance(value, NrbfReference):
            target = self.objects.get(value.object_id)
            if target is None:
                raise NrbfError("reference to unknown object id %d" % value.object_id)
            return self._resolve(target, seen)
        if isinstance(value, NrbfObject):
            if id(value) in seen:
                return value
            seen.add(id(value))
            value.members = [(name, self._resolve(member, seen))
                             for name, member in value.members]
            return value
        if isinstance(value, NrbfArray):
            if id(value) in seen:
                return value
            seen.add(id(value))
            value.values = [self._resolve(item, seen) for item in value.values]
            return value
        return value

    def record(self):
        record_type = self.byte()
        if record_type == 0:  # SerializationHeaderRecord
            self.root_id = self.int32()
            self.int32()  # header id
            major, minor = self.int32(), self.int32()
            if major != 1:
                raise NrbfError("unsupported BinaryFormatter version %d.%d" % (major, minor))
            return None
        if record_type == 1:  # ClassWithId
            object_id = self.int32()
            metadata_id = self.int32()
            try:
                definition = self.class_defs[metadata_id]
            except KeyError:
                raise NrbfError("ClassWithId %d refers to unknown metadata %d" % (
                    object_id, metadata_id))
            return self._class_values(object_id, definition)
        if record_type in (2, 3, 4, 5):  # class records
            return self._class(record_type)
        if record_type == 6:  # BinaryObjectString
            object_id = self.int32()
            value = self.string()
            self.objects[object_id] = value
            return value
        if record_type == 7:  # BinaryArray
            return self._binary_array()
        if record_type == 8:  # MemberPrimitiveTyped
            return self.primitive(self.byte())
        if record_type == 9:  # MemberReference
            return NrbfReference(self.int32())
        if record_type == 10:  # ObjectNull
            return None
        if record_type == 11:  # MessageEnd
            return _END
        if record_type == 12:  # BinaryLibrary
            library_id = self.int32()
            self.libraries[library_id] = self.string()
            return None
        if record_type == 13:  # ObjectNullMultiple256
            return _Nulls(self.byte())
        if record_type == 14:  # ObjectNullMultiple
            return _Nulls(self.int32())
        if record_type == 15:  # ArraySinglePrimitive
            return self._array_single_primitive()
        if record_type == 16:  # ArraySingleObject
            return self._array_single_object()
        if record_type == 17:  # ArraySingleString
            return self._array_single_string()
        raise NrbfError("unsupported record type %d at byte %d" % (record_type, self.pos - 1))

    def _member_types(self, count):
        binary_types = [self.byte() for _ in range(count)]
        types = []
        for binary_type in binary_types:
            if binary_type == PRIMITIVE:
                types.append(MemberType(PRIMITIVE, primitive=self.byte()))
            elif binary_type in (STRING, OBJECT, OBJECT_ARRAY, STRING_ARRAY):
                types.append(MemberType(binary_type))
            elif binary_type == SYSTEM_CLASS:
                types.append(MemberType(SYSTEM_CLASS, name=self.string()))
            elif binary_type == CLASS:
                types.append(MemberType(CLASS, name=self.string(),
                                        library=self.libraries.get(self.int32())))
            elif binary_type == PRIMITIVE_ARRAY:
                types.append(MemberType(PRIMITIVE_ARRAY, primitive=self.byte()))
            else:
                raise NrbfError("unsupported member binary type %d" % binary_type)
        return types

    def _class(self, record_type):
        object_id = self.int32()
        name = self.string()
        count = self.int32()
        member_names = [self.string() for _ in range(count)]
        if record_type in (4, 5):
            member_types = self._member_types(count)
        else:
            member_types = [MemberType(OBJECT) for _ in range(count)]
        if record_type in (3, 5):
            library = self.libraries.get(self.int32())
        else:
            library = None
        definition = (name, library, member_names, member_types)
        self.class_defs[object_id] = definition
        return self._class_values(object_id, definition)

    def _class_values(self, object_id, definition):
        name, library, member_names, member_types = definition
        obj = NrbfObject(name, library=library, object_id=object_id,
                         member_types=member_types, value_type=object_id < 0,
                         system=library is None)
        self.objects[object_id] = obj
        for member_name, member_type in zip(member_names, member_types):
            obj.members.append((member_name, self.value(member_type)))
        return obj

    def value(self, member_type):
        binary_type = member_type.binary_type
        if binary_type == PRIMITIVE:
            return self.primitive(member_type.primitive)
        if binary_type in (STRING, OBJECT, SYSTEM_CLASS, CLASS, OBJECT_ARRAY,
                           STRING_ARRAY, PRIMITIVE_ARRAY):
            value = self.record()
            if value is _END:
                raise NrbfError("unexpected MessageEnd in a member value")
            return value
        raise NrbfError("unsupported binary type %d" % binary_type)

    def _array_values(self, count, element_type):
        values = []
        while len(values) < count:
            if element_type == "primitive":
                raise AssertionError
            value = self.record()
            if value is _END:
                raise NrbfError("unexpected MessageEnd in an array")
            if isinstance(value, _Nulls):
                values.extend([None] * value.count)
            else:
                values.append(value)
        if len(values) != count:
            raise NrbfError("array has %d values, expected %d" % (len(values), count))
        return values

    def _array_single_primitive(self):
        object_id = self.int32()
        length = self.int32()
        primitive = self.byte()
        if primitive == NULL:
            values = [None] * length
        else:
            values = [self.primitive(primitive) for _ in range(length)]
        array = NrbfArray(values, element_type=primitive_type(primitive), object_id=object_id)
        self.objects[object_id] = array
        return array

    def _array_single_object(self):
        object_id = self.int32()
        length = self.int32()
        array = NrbfArray([], element_type=object_type(), object_id=object_id)
        self.objects[object_id] = array
        array.values = self._array_values(length, "object")
        return array

    def _array_single_string(self):
        object_id = self.int32()
        length = self.int32()
        array = NrbfArray([], element_type=string_type(), object_id=object_id)
        self.objects[object_id] = array
        array.values = self._array_values(length, "string")
        return array

    def _binary_array(self):
        object_id = self.int32()
        binary_array_type = self.byte()
        rank = self.int32()
        lengths = [self.int32() for _ in range(rank)]
        lower_bounds = None
        if binary_array_type in (3, 4, 5):
            lower_bounds = [self.int32() for _ in range(rank)]
        binary_type = self.byte()
        element_type = None
        primitive = None
        type_name = None
        library = None
        if binary_type == PRIMITIVE:
            primitive = self.byte()
            element_type = primitive_type(primitive)
        elif binary_type == SYSTEM_CLASS:
            type_name = self.string()
            element_type = system_class_type(type_name)
        elif binary_type == CLASS:
            type_name = self.string()
            library = self.libraries.get(self.int32())
            element_type = class_type(type_name, library)
        elif binary_type in (STRING, OBJECT):
            element_type = MemberType(binary_type)
        else:
            raise NrbfError("unsupported BinaryArray element type %d" % binary_type)

        array = NrbfArray([], element_type=element_type, object_id=object_id, rank=rank,
                          lengths=lengths, lower_bounds=lower_bounds, kind="binary")
        self.objects[object_id] = array

        if binary_array_type == 0:  # single-dimensional, zero-based
            count = lengths[0] if lengths else 0
            if binary_type == PRIMITIVE:
                array.values = [self.primitive(primitive) for _ in range(count)]
            else:
                array.values = self._array_values(count, "object")
            return array
        if binary_array_type == 2:  # rectangular
            count = 1
            for length in lengths:
                count *= length
            if binary_type != PRIMITIVE:
                raise NrbfError("rectangular BinaryArray of objects is not supported")
            array.values = [self.primitive(primitive) for _ in range(count)]
            return array
        raise NrbfError("BinaryArray type %d is not supported" % binary_array_type)


class _Nulls:
    def __init__(self, count):
        self.count = count


def _decimal_from_bits(lo, mid, hi, flags):
    sign = -1 if flags & 0x80000000 else 1
    scale = (flags >> 16) & 0xFF
    value = (hi << 64) | (mid << 32) | lo
    return Decimal(value).scaleb(-scale) * sign


def loads(data):
    """Parse one BinaryFormatter stream and return its root object."""
    return _Reader(data).read()


# ---- writer --------------------------------------------------------------------------------

class _Writer:
    def __init__(self):
        self.data = bytearray()
        self.library_ids = {}
        self.next_library = 2
        self.ids = {}          # id(object) -> positive object id
        self.next_object = 2   # 1 is the root
        self.next_value = -1   # negative ids mark value types
        self.queue = []
        self.queued = set()

    # ---- primitives ---------------------------------------------------------------------

    def raw(self, data):
        self.data += data

    def byte(self, value):
        self.data += struct.pack("<B", value)

    def int32(self, value):
        self.data += struct.pack("<i", value)

    def _7bit(self, value):
        while value >= 0x80:
            self.byte((value & 0x7F) | 0x80)
            value >>= 7
        self.byte(value)

    def string(self, value):
        encoded = value.encode("utf-8", "surrogatepass")
        self._7bit(len(encoded))
        self.raw(encoded)

    def primitive(self, primitive, value):
        if primitive == NULL:
            return
        if primitive == DECIMAL:
            raise NotImplementedError("Decimal fields are not used by the runtime profile")
        fmt = _PRIMITIVE_FORMATS.get(primitive)
        if fmt is None:
            raise NrbfError("cannot write primitive type %d" % primitive)
        self.raw(struct.pack(fmt, value))

    # ---- object table -------------------------------------------------------------------

    def _new_id(self):
        value = self.next_object
        self.next_object += 1
        return value

    def _new_value_id(self):
        value = self.next_value
        self.next_value -= 1
        return value

    def object_id(self, value):
        """The id of a reference type, scheduling it if new."""
        key = id(value)
        if key in self.ids:
            return self.ids[key]
        object_id = self._new_id()
        self.ids[key] = object_id
        self.queue.append(value)
        self.queued.add(key)
        return object_id

    def value_object_id(self, value):
        """A fresh negative id for a value type (enums, structs)."""
        object_id = self._new_value_id()
        self.ids[id(value)] = object_id
        return object_id

    def definition_id(self, value):
        return self.ids.get(id(value))

    def write_ref(self, value):
        if value is None:
            self.byte(10)  # ObjectNull
            return
        if isinstance(value, str):
            object_id = self._new_id()
            self.byte(6)  # BinaryObjectString
            self.int32(object_id)
            self.string(value)
            return
        if isinstance(value, bool):
            value = int(value)
        if isinstance(value, (int, float)):
            self.byte(8)  # MemberPrimitiveTyped
            primitive = INT32 if isinstance(value, int) else DOUBLE
            self.byte(primitive)
            self.primitive(primitive, value)
            return
        if isinstance(value, NrbfObject) and value.value_type:
            self._class(value, self.value_object_id(value))
            return
        if isinstance(value, (NrbfObject, NrbfArray)):
            object_id = self.object_id(value)
            self.byte(9)  # MemberReference
            self.int32(object_id)
            return
        raise NrbfError("cannot write %r" % (value,))

    # ---- class records ------------------------------------------------------------------

    @staticmethod
    def _binary_type(member_type):
        return member_type.binary_type

    def _write_member_types(self, member_types):
        for member_type in member_types:
            self.byte(member_type.binary_type)
        for member_type in member_types:
            if member_type.binary_type == PRIMITIVE or member_type.binary_type == PRIMITIVE_ARRAY:
                self.byte(member_type.primitive)
            elif member_type.binary_type == SYSTEM_CLASS:
                self.string(member_type.name)
            elif member_type.binary_type == CLASS:
                self.string(member_type.name)
                self.int32(self.library_ids[member_type.library])

    def _class(self, obj, object_id):
        record_type = 4 if obj.system else 5
        self.byte(record_type)
        self.int32(object_id)
        self.string(obj.name)
        self.int32(len(obj.members))
        for name, _ in obj.members:
            self.string(name)
        if obj.member_types is None:
            raise NrbfError("class %s has no member types" % obj.name)
        if len(obj.member_types) != len(obj.members):
            raise NrbfError("class %s has mismatched members and types" % obj.name)
        self._write_member_types(obj.member_types)
        if record_type == 5:
            self.int32(self.library_ids[obj.library])
        for (_, value), member_type in zip(obj.members, obj.member_types):
            self.member_value(value, member_type)

    def member_value(self, value, member_type):
        if member_type.binary_type == PRIMITIVE:
            self.primitive(member_type.primitive, value)
        elif member_type.binary_type == STRING:
            if value is None:
                self.byte(10)
            elif isinstance(value, str):
                object_id = self._new_id()
                self.byte(6)
                self.int32(object_id)
                self.string(value)
            else:
                raise NrbfError("string field has %r" % (value,))
        else:
            self.write_ref(value)

    # ---- arrays -------------------------------------------------------------------------

    def _array_type_info(self, element_type):
        self.byte(element_type.binary_type)
        if element_type.binary_type == PRIMITIVE:
            self.byte(element_type.primitive)
        elif element_type.binary_type == SYSTEM_CLASS:
            self.string(element_type.name)
        elif element_type.binary_type == CLASS:
            self.string(element_type.name)
            self.int32(self.library_ids[element_type.library])

    def _array(self, array):
        object_id = self.ids[id(array)]
        if array.kind == "single":
            element_type = array.element_type
            if element_type.binary_type == STRING:
                self.byte(17)  # ArraySingleString
                self.int32(object_id)
                self.int32(len(array.values))
                for value in array.values:
                    if value is None:
                        self.byte(10)
                    else:
                        string_id = self._new_id()
                        self.byte(6)
                        self.int32(string_id)
                        self.string(value)
                return
            if element_type.binary_type == PRIMITIVE:
                self.byte(15)  # ArraySinglePrimitive
                self.int32(object_id)
                self.int32(len(array.values))
                self.byte(element_type.primitive)
                for value in array.values:
                    self.primitive(element_type.primitive, value)
                return
            if element_type.binary_type == OBJECT:
                self.byte(16)  # ArraySingleObject
                self.int32(object_id)
                self.int32(len(array.values))
                for value in array.values:
                    self.write_ref(value)
                return
            raise NrbfError("ArraySingle does not support element type %d" %
                            element_type.binary_type)

        if array.kind != "binary":
            raise NrbfError("unknown array kind %r" % (array.kind,))
        self.byte(7)  # BinaryArray
        self.int32(object_id)
        self.byte(0)  # Single
        self.int32(1)  # rank
        self.int32(len(array.values))
        self._array_type_info(array.element_type)
        element_type = array.element_type
        for value in array.values:
            if element_type.binary_type == PRIMITIVE:
                self.primitive(element_type.primitive, value)
            elif element_type.binary_type == STRING:
                if value is None:
                    self.byte(10)
                else:
                    string_id = self._new_id()
                    self.byte(6)
                    self.int32(string_id)
                    self.string(value)
            else:
                self.write_ref(value)

    # ---- whole stream -------------------------------------------------------------------

    def write(self, root):
        if not isinstance(root, NrbfObject):
            raise NrbfError("the root must be a class object")
        self.object_id_value = self.object_id(root)
        self._collect_libraries(root)
        # Header
        self.byte(0)
        self.int32(self.object_id_value)
        self.int32(-1)
        self.int32(1)
        self.int32(0)
        # Libraries name the assemblies used by class records and member types.
        for name, library_id in self.library_ids.items():
            self.byte(12)  # BinaryLibrary
            self.int32(library_id)
            self.string(name)
        # Breadth-first, as BinaryFormatter writes it: a reference member comes first,
        # the record it names is written after the parent.
        while self.queue:
            value = self.queue.pop(0)
            if isinstance(value, NrbfObject):
                self._class(value, self.ids[id(value)])
            elif isinstance(value, NrbfArray):
                self._array(value)
            else:
                raise NrbfError("cannot write queued %r" % (value,))
        self.byte(11)  # MessageEnd
        return bytes(self.data)

    def _collect_libraries(self, value, seen=None):
        if seen is None:
            seen = set()
        if isinstance(value, NrbfObject):
            if id(value) in seen:
                return
            seen.add(id(value))
            if value.library:
                self._library(value.library)
            if value.member_types:
                for member_type in value.member_types:
                    if member_type.library:
                        self._library(member_type.library)
            for _, member in value.members:
                self._collect_libraries(member, seen)
        elif isinstance(value, NrbfArray):
            if id(value) in seen:
                return
            seen.add(id(value))
            if value.element_type and value.element_type.library:
                self._library(value.element_type.library)
            for member in value.values:
                self._collect_libraries(member, seen)

    def _library(self, name):
        if name not in self.library_ids:
            self.library_ids[name] = self.next_library
            self.next_library += 1


def dumps(root):
    """Write a graph as a BinaryFormatter (NRBF) stream."""
    return _Writer().write(root)



# ---- canonical text ------------------------------------------------------------------------

def canonical(value, indent=0):
    """A stable, readable rendering of a graph, for debugging and golden comparisons."""
    pad = "  " * indent
    if isinstance(value, NrbfObject):
        lines = [value.full_name + " {"]
        for name, member in value.members:
            lines.append("  " * (indent + 1) + name + " = " +
                         canonical(member, indent + 1).lstrip())
        lines.append(pad + "}")
        return "\n".join(lines)
    if isinstance(value, NrbfArray):
        if not value.values:
            return "[]"
        lines = ["["]
        for item in value.values:
            lines.append("  " * (indent + 1) + canonical(item, indent + 1).lstrip())
        lines.append(pad + "]")
        return "\n".join(lines)
    if isinstance(value, str):
        return repr(value)
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
