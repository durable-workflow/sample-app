<?php

declare(strict_types=1);

namespace Tests\Unit;

use PHPUnit\Framework\TestCase;
use Symfony\Component\Process\Process;

final class ArtifactTupleContractTest extends TestCase
{
    public function test_stable_artifact_tuple_drives_every_public_runtime(): void
    {
        $tuple = json_decode(
            (string) file_get_contents($this->path('polyglot/qualified-artifact-tuple.json')),
            true,
            flags: JSON_THROW_ON_ERROR,
        );

        $this->assertSame('durable-workflow.sample-app.polyglot-qualified-artifact-tuple', $tuple['schema']);
        $this->assertSame(1, $tuple['schemaVersion']);
        $this->assertSame(
            ['cli', 'sdk-php', 'sdk-python', 'sdk-rust', 'server', 'waterline', 'workflow'],
            array_keys($tuple['artifacts']),
        );

        foreach ($tuple['artifacts'] as $version) {
            $this->assertMatchesRegularExpression('/^\d+\.\d+\.\d+$/D', $version);
        }

        // Native Server 3.x embeds no Workflow package; the tuple pins its
        // multi-architecture image index by digest instead.
        $this->assertArrayNotHasKey('serverComponents', $tuple);
        $this->assertMatchesRegularExpression(
            '/^durableworkflow\/server:'.preg_quote($tuple['artifacts']['server'], '/').'@sha256:[0-9a-f]{64}$/',
            $tuple['serverImage'],
        );

        $assignments = $this->resolveArtifacts();
        $this->assertSame($tuple['serverImage'], $assignments['DURABLE_SERVER_IMAGE']);
        $this->assertSame($tuple['artifacts']['server'], $assignments['DURABLE_SERVER_VERSION']);
        $this->assertArrayNotHasKey('DURABLE_SERVER_WORKFLOW_VERSION', $assignments);
        $this->assertSame($tuple['artifacts']['cli'], $assignments['DURABLE_WORKFLOW_CLI_VERSION']);
        $this->assertSame($tuple['artifacts']['sdk-php'], $assignments['DURABLE_WORKFLOW_PHP_SDK_VERSION']);
        $this->assertSame($tuple['artifacts']['sdk-python'], $assignments['DURABLE_WORKFLOW_PYTHON_SDK_VERSION']);
        $this->assertSame($tuple['artifacts']['sdk-rust'], $assignments['DURABLE_WORKFLOW_RUST_SDK_VERSION']);
        $this->assertSame($tuple['artifacts']['workflow'], $assignments['DURABLE_WORKFLOW_WORKFLOW_VERSION']);
        $this->assertSame($tuple['artifacts']['waterline'], $assignments['DURABLE_WORKFLOW_WATERLINE_VERSION']);
        $this->assertSame(
            'durable-workflow/sdk:'.$tuple['artifacts']['sdk-php'],
            $assignments['DURABLE_WORKFLOW_PHP_SDK_PIN'],
        );
    }

    public function test_artifact_resolver_accepts_stable_overrides_and_rejects_prereleases(): void
    {
        $assignments = $this->resolveArtifacts([
            'SAMPLE_APP_RUST_SDK_VERSION' => '3.2.0',
            'SAMPLE_APP_PHP_SDK_PIN' => 'durable-workflow/sdk:2.4.5',
        ]);

        $this->assertSame('3.2.0', $assignments['DURABLE_WORKFLOW_RUST_SDK_VERSION']);
        $this->assertSame('2.4.5', $assignments['DURABLE_WORKFLOW_PHP_SDK_VERSION']);
        $this->assertSame('durable-workflow/sdk:2.4.5', $assignments['DURABLE_WORKFLOW_PHP_SDK_PIN']);

        $process = new Process(
            [$this->path('scripts/resolve-current-artifacts.sh')],
            env: ['SAMPLE_APP_RUST_SDK_VERSION' => '5.5.1-rc.1'],
        );
        $process->run();

        $this->assertFalse($process->isSuccessful());
        $this->assertStringContainsString('must be a stable 2.x, 3.x, 4.x or 5.x version', $process->getErrorOutput());
    }

    public function test_current_sdk_majors_resolve_as_overrides(): void
    {
        $current = $this->resolveArtifacts([
            'SAMPLE_APP_RUST_SDK_VERSION' => '5.5.1',
            'SAMPLE_APP_PHP_SDK_PIN' => 'durable-workflow/sdk:3.45.1',
            'SAMPLE_APP_PYTHON_SDK_VERSION' => '2.39.0',
            'SAMPLE_APP_SERVER_VERSION' => '3.35.1',
        ]);

        $this->assertSame('5.5.1', $current['DURABLE_WORKFLOW_RUST_SDK_VERSION']);
        $this->assertSame('3.45.1', $current['DURABLE_WORKFLOW_PHP_SDK_VERSION']);
        $this->assertSame('durable-workflow/sdk:3.45.1', $current['DURABLE_WORKFLOW_PHP_SDK_PIN']);
        $this->assertSame('2.39.0', $current['DURABLE_WORKFLOW_PYTHON_SDK_VERSION']);
        $this->assertSame('3.35.1', $current['DURABLE_SERVER_VERSION']);

        foreach ([
            ['SAMPLE_APP_RUST_SDK_VERSION' => '6.0.0'],
            ['SAMPLE_APP_PHP_SDK_VERSION' => '4.0.0'],
            ['SAMPLE_APP_PHP_SDK_VERSION' => '3.0.0-rc.1'],
            ['SAMPLE_APP_PYTHON_SDK_VERSION' => '3.0.0'],
        ] as $environment) {
            $process = new Process([$this->path('scripts/resolve-current-artifacts.sh')], env: $environment);
            $process->run();
            $this->assertFalse($process->isSuccessful());
        }
    }

    public function test_current_sdk_majors_resolve_in_the_qualified_tuple(): void
    {
        $tuple = json_decode((string) file_get_contents($this->path('polyglot/qualified-artifact-tuple.json')), true, flags: JSON_THROW_ON_ERROR);
        $tuple['artifacts']['sdk-php'] = '3.45.1';
        $tuple['artifacts']['sdk-python'] = '2.39.0';
        $tuple['artifacts']['sdk-rust'] = '5.5.1';
        $tuple['artifacts']['server'] = '3.35.1';
        $tuple['serverImage'] = 'durableworkflow/server:3.35.1@sha256:'.str_repeat('a', 64);
        $tuplePath = tempnam(sys_get_temp_dir(), 'dw-current-sdk-tuple-');
        try {
            file_put_contents($tuplePath, json_encode($tuple, JSON_THROW_ON_ERROR));
            $environment = ['DURABLE_WORKFLOW_ARTIFACT_TUPLE_FILE' => $tuplePath];
            $resolved = $this->resolveArtifacts($environment);
            $this->assertSame('3.45.1', $resolved['DURABLE_WORKFLOW_PHP_SDK_VERSION']);
            $this->assertSame('2.39.0', $resolved['DURABLE_WORKFLOW_PYTHON_SDK_VERSION']);
            $this->assertSame('5.5.1', $resolved['DURABLE_WORKFLOW_RUST_SDK_VERSION']);
            $this->assertSame($tuple['serverImage'], $resolved['DURABLE_SERVER_IMAGE']);

            foreach (['6.0.0', "5.5.1\n"] as $invalidVersion) {
                $tuple['artifacts']['sdk-rust'] = $invalidVersion;
                file_put_contents($tuplePath, json_encode($tuple, JSON_THROW_ON_ERROR));
                $process = new Process([$this->path('scripts/resolve-current-artifacts.sh')], env: $environment);
                $process->run();
                $this->assertFalse($process->isSuccessful());
                $this->assertStringContainsString('artifact sdk-rust must be a stable', $process->getErrorOutput());
            }
        } finally {
            unlink($tuplePath);
        }
    }

    public function test_server_selection_requires_the_native_server(): void
    {
        $tag = $this->resolveArtifacts(['SAMPLE_APP_SERVER_VERSION' => '3.0.9']);
        $this->assertSame('durableworkflow/server:3.0.9', $tag['DURABLE_SERVER_IMAGE']);
        $this->assertSame('3.0.9', $tag['DURABLE_SERVER_VERSION']);

        $image = $this->resolveArtifacts(['SAMPLE_APP_SERVER_IMAGE' => 'ghcr.io/durable-workflow/server:3.1.0']);
        $this->assertSame('ghcr.io/durable-workflow/server:3.1.0', $image['DURABLE_SERVER_IMAGE']);
        $this->assertSame('3.1.0', $image['DURABLE_SERVER_VERSION']);

        foreach ([
            ['SAMPLE_APP_SERVER_VERSION' => '2.11.8'],
            ['SAMPLE_APP_SERVER_IMAGE' => 'durableworkflow/server:2.11.8'],
        ] as $environment) {
            $process = new Process([$this->path('scripts/resolve-current-artifacts.sh')], env: $environment);
            $process->run();
            $this->assertFalse($process->isSuccessful());
            $this->assertStringContainsString('must be a stable native 3.x version', $process->getErrorOutput());
        }

        $tuple = json_decode((string) file_get_contents($this->path('polyglot/qualified-artifact-tuple.json')), true, flags: JSON_THROW_ON_ERROR);
        foreach ([
            fn (array $tuple): array => [...$tuple, 'serverComponents' => ['workflow' => '2.17.1']],
            fn (array $tuple): array => [...$tuple, 'serverImage' => 'durableworkflow/server:3.0.2'],
            fn (array $tuple): array => [...$tuple, 'serverImage' => 'durableworkflow/server:3.0.1@sha256:'.str_repeat('a', 64)],
        ] as $mutate) {
            $path = tempnam(sys_get_temp_dir(), 'dw-native-tuple-');
            try {
                file_put_contents($path, json_encode($mutate($tuple), JSON_THROW_ON_ERROR));
                $process = new Process(
                    [$this->path('scripts/resolve-current-artifacts.sh')],
                    env: ['DURABLE_WORKFLOW_ARTIFACT_TUPLE_FILE' => $path],
                );
                $process->run();
                $this->assertFalse($process->isSuccessful());
            } finally {
                unlink($path);
            }
        }
    }

    /** @param array<string, string> $environment */
    private function resolveArtifacts(array $environment = []): array
    {
        $process = new Process(
            [$this->path('scripts/resolve-current-artifacts.sh')],
            env: $environment,
        );
        $process->mustRun();

        $assignments = [];
        foreach (preg_split('/\R/', trim($process->getOutput())) ?: [] as $line) {
            [$name, $value] = explode('=', $line, 2);
            $assignments[$name] = $value;
        }

        return $assignments;
    }

    private function path(string $path): string
    {
        return dirname(__DIR__, 2).'/'.$path;
    }
}
