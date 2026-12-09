import { describe, expect, test } from 'claude-code/testing'

import { checkLightningCommand } from './guard'

describe('checkLightningCommand', () => {
  test('blocks DEBUG=1 with lightning CLI, env wrapper, export, and uvx lightning-sdk', () => {
    expect(checkLightningCommand('DEBUG=1 lightning job list')).toContain('Authorization')
    expect(checkLightningCommand('LIGHTNING_DEBUG=1 lightning api /v1/memberships')).toContain('Authorization')
    expect(checkLightningCommand('env DEBUG=1 lightning job list')).toContain('Authorization')
    expect(checkLightningCommand('export LIGHTNING_DEBUG=1 && lightning job list')).toContain('Authorization')
    expect(checkLightningCommand('DEBUG=1 uvx lightning-sdk job list')).toContain('Authorization')
  })

  test('allows DEBUG=0, unrelated commands, and DEBUG=1 inside remote --command payloads', () => {
    expect(checkLightningCommand('DEBUG=0 LIGHTNING_DEBUG=0 lightning job list')).toBeNull()
    expect(checkLightningCommand('DEBUG=1 pytest tests/')).toBeNull()
    expect(
      checkLightningCommand('lightning job run --name test --machine CPU --image py --command "DEBUG=1 python train.py"'),
    ).toBeNull()
  })

  test('blocks credentials passed via lightning job run -e (including uvx lightning-sdk)', () => {
    expect(
      checkLightningCommand('lightning job run --name test --machine CPU --image py -e HF_TOKEN=hf_fake_test_token --command "echo hi"'),
    ).toContain('HF_TOKEN')
    expect(
      checkLightningCommand('uvx lightning-sdk job run --name test --machine CPU --image py --env WANDB_API_KEY=test-secret --command "echo hi"'),
    ).toContain('WANDB_API_KEY')
  })

  test('allows non-secret -e flags on lightning job run', () => {
    expect(
      checkLightningCommand('lightning job run --name test --machine CPU --image py -e RUN_MODE=prod --command "echo hi"'),
    ).toBeNull()
  })

  test('blocks non-interactive delete without -y/--yes even when chained with another -y command or uvx', () => {
    expect(checkLightningCommand('lightning job delete my-job --teamspace org/ts')).toContain('-y')
    expect(checkLightningCommand('lightning studio delete my-studio --teamspace org/ts')).toContain('-y')
    expect(checkLightningCommand('uvx lightning-sdk job delete my-job --teamspace org/ts')).toContain('-y')
    expect(checkLightningCommand('lightning job delete my-job --teamspace org/ts && apt-get install -y curl')).toContain('-y')
  })

  test('allows delete with -y, --yes, or --help', () => {
    expect(checkLightningCommand('lightning job delete my-job --teamspace org/ts -y')).toBeNull()
    expect(checkLightningCommand('uvx lightning-sdk studio delete my-studio --teamspace org/ts --yes')).toBeNull()
    expect(checkLightningCommand('lightning job delete --help')).toBeNull()
  })
})
