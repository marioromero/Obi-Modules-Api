<?php
/**
 * Runner temporal de despliegue. NO se versiona con un token real:
 * ftp_deploy.py lo sube a public/_obi_deploy_<random>.php, lo ejecuta por
 * HTTPS y lo borra. El token se inyecta en tiempo de deploy.
 *
 * Acciones permitidas: clear-cache, migrate, migrate-status.
 */

declare(strict_types=1);

$expectedToken = '__TOKEN__';

if (($_POST['token'] ?? '') !== $expectedToken) {
    http_response_code(403);
    echo 'forbidden';
    exit;
}

$action = (string) ($_POST['action'] ?? '');
$path = (string) ($_POST['path'] ?? '');
$database = (string) ($_POST['database'] ?? '');

if (!in_array($action, ['clear-cache', 'migrate', 'migrate-status'], true)) {
    http_response_code(400);
    echo 'unknown action';
    exit;
}

ignore_user_abort(true);
set_time_limit(300);

$root = dirname(__DIR__);

try {
    require $root . '/vendor/autoload.php';
    $app = require $root . '/bootstrap/app.php';
    $kernel = $app->make(Illuminate\Contracts\Console\Kernel::class);
    $kernel->bootstrap();

    if ($action === 'clear-cache') {
        Illuminate\Support\Facades\Artisan::call('optimize:clear');
    } elseif ($action === 'migrate') {
        $params = ['--force' => true];
        if ($path !== '') {
            $params['--path'] = $path;
        }
        if ($database !== '') {
            $params['--database'] = $database;
        }
        Illuminate\Support\Facades\Artisan::call('migrate', $params);
    } else {
        $params = [];
        if ($database !== '') {
            $params['--database'] = $database;
        }
        Illuminate\Support\Facades\Artisan::call('migrate:status', $params);
    }

    $output = Illuminate\Support\Facades\Artisan::output();
} catch (Throwable $e) {
    http_response_code(500);
    $output = get_class($e) . ': ' . $e->getMessage();
}

// Autodestrucción; si falla, ftp_deploy.py lo borra por FTP.
@unlink(__FILE__);

header('Content-Type: text/plain; charset=utf-8');
echo $output;
