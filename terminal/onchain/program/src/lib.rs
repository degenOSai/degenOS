//! degenOS grade attestation program (Solana devnet demo).
//!
//! Stores one small account per graded wallet with the copier grade the off-chain grader computed:
//! a SHA-256 of the wallet id (never the address itself), the status, the wallet's own P&L and the
//! copier's net expectancy in basis points, sample sizes, the grader version and the as-of time.
//!
//! The account is a PDA with seeds `["grade", authority, wallet_hash]`, so every attester has its own
//! namespace and only the authority that created an attestation can update it. The program moves no
//! funds other than the rent for the attestation account, which the authority pays.
//!
//! Instruction 0, `Attest` (data = 1 tag byte + 73 payload bytes):
//!   wallet_hash [32] | status u8 | own_bps i32 | copier_bps i32 | copier_5m_bps i32 |
//!   n u16 | unique_tokens u16 | grader_version [16] | as_of i64   (little endian)
//! Accounts: [signer, writable] authority · [writable] attestation PDA · [] system program
#![allow(unexpected_cfgs, deprecated)]

use solana_program::{
    account_info::{next_account_info, AccountInfo},
    entrypoint,
    entrypoint::ProgramResult,
    msg,
    program::invoke_signed,
    program_error::ProgramError,
    pubkey::Pubkey,
    rent::Rent,
    system_instruction, system_program,
    sysvar::Sysvar,
};

pub const DISCRIMINATOR: &[u8; 8] = b"DOSGRADE";
pub const LAYOUT_VERSION: u8 = 1;
pub const PAYLOAD_LEN: usize = 32 + 1 + 4 + 4 + 4 + 2 + 2 + 16 + 8; // 73
/// discriminator 8 | layout 1 | bump 1 | authority 32 | payload 73 | slot 8
pub const ACCOUNT_LEN: usize = 8 + 1 + 1 + 32 + PAYLOAD_LEN + 8; // 123
pub const SEED: &[u8] = b"grade";

entrypoint!(process_instruction);

pub fn process_instruction(program_id: &Pubkey, accounts: &[AccountInfo], data: &[u8]) -> ProgramResult {
    let (tag, payload) = data.split_first().ok_or(ProgramError::InvalidInstructionData)?;
    if *tag != 0 || payload.len() != PAYLOAD_LEN {
        return Err(ProgramError::InvalidInstructionData);
    }
    if payload[32] > 3 {
        return Err(ProgramError::InvalidInstructionData); // status: 0 probation, 1 graded, 2 copyable, 3 demoted
    }
    let it = &mut accounts.iter();
    let authority = next_account_info(it)?;
    let attestation = next_account_info(it)?;
    let system = next_account_info(it)?;
    if !authority.is_signer || !authority.is_writable || !attestation.is_writable {
        return Err(ProgramError::MissingRequiredSignature);
    }
    if *system.key != system_program::ID {
        return Err(ProgramError::IncorrectProgramId);
    }
    let wallet_hash = &payload[..32];
    let (pda, bump) = Pubkey::find_program_address(&[SEED, authority.key.as_ref(), wallet_hash], program_id);
    if pda != *attestation.key {
        return Err(ProgramError::InvalidSeeds);
    }

    if attestation.data_is_empty() && attestation.lamports() == 0 {
        let rent = Rent::get()?.minimum_balance(ACCOUNT_LEN);
        invoke_signed(
            &system_instruction::create_account(authority.key, attestation.key, rent, ACCOUNT_LEN as u64, program_id),
            &[authority.clone(), attestation.clone(), system.clone()],
            &[&[SEED, authority.key.as_ref(), wallet_hash, &[bump]]],
        )?;
    } else {
        if attestation.owner != program_id || attestation.data_len() != ACCOUNT_LEN {
            return Err(ProgramError::InvalidAccountData);
        }
        let d = attestation.try_borrow_data()?;
        if &d[..8] != DISCRIMINATOR || &d[10..42] != authority.key.as_ref() {
            return Err(ProgramError::IllegalOwner);
        }
    }

    let slot = solana_program::clock::Clock::get()?.slot;
    let mut d = attestation.try_borrow_mut_data()?;
    d[..8].copy_from_slice(DISCRIMINATOR);
    d[8] = LAYOUT_VERSION;
    d[9] = bump;
    d[10..42].copy_from_slice(authority.key.as_ref());
    d[42..42 + PAYLOAD_LEN].copy_from_slice(payload);
    d[42 + PAYLOAD_LEN..].copy_from_slice(&slot.to_le_bytes());
    msg!("degenOS grade attested");
    Ok(())
}
