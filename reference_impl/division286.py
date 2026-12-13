"""
A Python reference implementation of 80286 DIV and IDIV, including FLAGS
observed on the Harris N80C286.
"""

from typing import NamedTuple

# Microcode addresses below are hexadecimal. Each pair gives the byte and word
# addresses, in that order. The comments map groups of ROM operations to the
# model. The real-mode tests check the result at the instruction boundary.

# Harris 80C286 microcode disassembly (r = register, m = memory)
# DIV r8    https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L342-L348
# DIV r16   https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L350-L356
# DIV m8    https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L358-L366
# DIV m16   https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L368-L376
# IDIV r8   https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L378-L388
# IDIV r16  https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L390-L400
# IDIV m8   https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L402-L414
# IDIV m16  https://github.com/dbalsom/x86_microcode/blob/main/80286/cmos/intel286_microcode.txt#L416-L428

# ALU operators used by DIV and IDIV
#
# Code | Disassembly      | Operation         | Role in the division model
# -----+------------------+-------------------+-----------------------------------------------------
# 10h  | PASS             | Pass operand      | Start with the high half of the dividend (AH or DX).
# 3Ah  | LDCNTR           | Load counter      | Set the repeat count to 7/15 for DIV or 6/14 for IDIV.
# 18h  | IDIV_PREPARE     | Signed setup      | Use the operand signs to select addition or subtraction.
# 1Fh  | DIV_ITERATE      | Division trial    | Repeat the trial and shift a quotient bit into X2.
# 1Dh  | DIV_FINISH_STAGE | Final trial       | Finish the division loop and retain the trial remainder.
# 19h  | IDIV_SIGN_FINISH | Signed correction | Try the final remainder correction for IDIV.
# 17h  | ARITH_FINISH     | Arithmetic finish | Establish the arithmetic flags from the final stage.
# 1Ah  | QUOTIENT_SIGN    | Signed quotient   | Check the signed range and apply the quotient sign.

# Mask for applying division flags result.
# flags = (old_flags & ~ARITHMETIC_FLAGS) | result.flags
# Mask represents OF, SF, ZF, AF, PF and CF
ARITHMETIC_FLAGS = 0x08D5  

class DivisionResult(NamedTuple):
    quotient: int
    remainder: int
    flags: int

class DivideError(ArithmeticError):
    """Vector 0. Merge flags into FLAGS before pushing the exception frame."""

    def __init__(self, flags: int):
        super().__init__("80286 divide error")
        self.flags = flags

def _status(value, sign):
    """SF, ZF and PF for an operand-width result."""
    parity = (value & 0xFF).bit_count() % 2 == 0
    return (0x80 if value & sign else 0) | (0x40 if value == 0 else 0) | (parity << 2)

def _unsigned(dividend, divisor, width, mask, sign):
    # DIV setup starts at 0FF/106 (register) or 10D/116 (memory).
    # Byte DIV copies AL into X2 and sets the repeat counter to 7.
    # Word DIV copies AX into X2 and sets the repeat counter to 15.
    partial = dividend >> width
    if partial >= divisor:
        # ALU 1Fh repeats at 101/108 (register) or 111/11A (memory).
        # On a fault the last trial subtraction supplies all six flags.
        for bit in range(width - 1, 0, -1):
            if partial >= divisor:
                partial -= divisor
        
            partial = ((partial << 1) | ((dividend >> bit) & 1)) & (2 * mask + 1)
        
        lhs = partial & mask
        diff = (lhs - divisor) & mask
        flags = _status(diff, sign) | ((lhs ^ divisor ^ diff) & 0x10)

        if (lhs ^ divisor) & (lhs ^ diff) & sign:
            flags |= 0x800
        
        raise DivideError(flags | int(lhs < divisor))

    # The successful result can be modelled as a normal division.
    # ALU 1Dh and 17h finalize it at 102-103/109-10A (register) or 
    # 112-113/11B-11C (memory).
    quotient, remainder = divmod(dividend, divisor)
    carry = quotient % 2 == 0 or remainder + divisor > mask
    flags = _status(remainder, sign) | 0x10 | (0x801 if carry else 0)
    
    return DivisionResult(quotient, remainder, flags)

def _signed(dividend, divisor, width, mask, sign):
    # Signed setup uses ALU 18h at 121/12C (register) or 139/146 (memory).
    negative = bool(dividend & (sign << width))
    divisor_negative = bool(divisor & sign)

    # For each quotient bit, try subtracting the divisor from the partial
    # remainder if the operand signs match, or adding it if they differ.
    # Use the adder for both. A carry out of the top bit means the addition
    # exceeded the operand width, or the subtraction didn't need a borrow.
    subtract = negative == divisor_negative
    addend = ((1 << width) - divisor) if subtract else divisor
    remainder = dividend >> width
    quotient = 0
    
    # ALU 1Fh repeats at 122/12D (register) or 13A/147 (memory).
    # The final trial uses ALU 1Dh at the following address. This loop
    # groups the incoming dividend bit and its trial in one iteration.
    for bit in reversed(range(width)):
        # Here's where we see the 286's 'overflow bug' in action.
        # The cause of it is the remainder being shifted left by 1.

        # In F6.7 test 4297:
        # 1. The first trial gives 0xC7 + 0xB9 = 0x180. The divider accepts it, 
        #    emits a quotient bit of 1, and keeps 0x80 as the partial remainder.
        # 2. On the next shift, (0x80 << 1) & 0xFF gives 0x00. The incoming
        #    dividend bit is also zero. With that high bit gone, all seven
        #    remaining trials emit 0.
        # 3. The quotient bits are now 10000000, a magnitude of 128. The
        #    operands have opposite signs, so the range check allows that
        #    magnitude: −128 fits in AL. The remainder is 57, giving AX = 0x3980.
        remainder = ((remainder << 1) & mask) | ((dividend >> bit) & 1)
        trial = remainder + addend

        # Keep the result and emit a 1 if the carry differs from the dividend
        # sign bit. Otherwise keep the partial remainder and emit a 0.
        accepted = (trial > mask) != negative
        if accepted:
            remainder = trial & mask
        quotient = (quotient << 1) | int(accepted)

    # Remainder correction at 124-126/12F-131 (register) or 13C-13E/149-14B (memory).
    # ALU 19h tries one more subtraction or addition using the same divisor.

    # If the low byte or word of the trial is zero, clear the remainder and
    # increment the quotient magnitude. Otherwise keep both values.
    
    # ALU 17h finalizes the arithmetic flags. The next microinstruction copies
    # the corrected remainder from SIGMA to COUNT_TMP for later writeback.
    trial = remainder + addend
    carry = (trial <= mask) if subtract else (trial > mask)
    if (trial & mask) == 0:
        remainder = 0
        quotient += 1

    flags = _status(remainder, sign) | 0x10 | (0x801 if carry else 0)
    negative_quotient = negative != divisor_negative
    
    # ALU 1Ah operates on X2 at 127/132 (register) or 13F/14C (memory).
    # If the signed range check passes, the next two microinstructions write
    # the quotient to AL or AX, then the remainder to AH or DX, respectively.
    if divisor == 0 or quotient > (sign if negative_quotient else sign - 1):
        raise DivideError(flags)
    
    if negative_quotient:
        quotient = -quotient & mask
    
    return DivisionResult(quotient, remainder, flags)

def divide(dividend: int, divisor: int, width: int, *, signed: bool) -> DivisionResult:
    """Divide AX (width 8) or DX:AX (width 16) by the specified operand divisor.

    Inputs are truncated to their register widths. 
    Quotient and remainder are register bit patterns. 
    Both success and DivideError supply only the six arithmetic FLAGS bits,
    suitable for merging with ARITHMETIC_FLAGS.
    """
    if width not in (8, 16):
        raise ValueError("operand width must be 8 or 16")
    
    mask = (1 << width) - 1
    dividend &= (1 << (2 * width)) - 1
    operation = _signed if signed else _unsigned

    return operation(dividend, divisor & mask, width, mask, 1 << (width - 1))
