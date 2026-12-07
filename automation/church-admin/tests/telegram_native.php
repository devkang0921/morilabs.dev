<?php
// Real bridge helpers in the existing in-memory PHP runner; no production files or AI calls.
$runTelegramBridge = function (array $nodes, string $command, array $input) use ($sources, $queueLibrary): array {
    $code = '<?php ' . substr($sources['shorts-settings-lib.php'], 5)
        . substr(str_replace("'/home/xn--9d0b27ilqohhkr7l/shorts-review'", "'fixture://review'", $sources['shorts-lib.php']), 5)
        . substr(str_replace("'/home/xn--9d0b27ilqohhkr7l/sermon-shorts-media/music'", "'fixture://music'", $queueLibrary), 5)
        . substr($sources['shorts-telegram-lib.php'], 5)
        . substr($sources['_memory_fs.php'], 5)
        . 'AdminMemoryFiles::$nodes=' . var_export($nodes, true) . ';'
        . 'try {echo json_encode(shorts_telegram_bridge(SHORTS_QUEUE_ROOT,' . var_export($command, true) . ','
        . var_export($input, true) . '));} catch(ShortsReviewException $e){echo json_encode(["error"=>$e->getCode()]);}'
        . 'catch(RuntimeException $e){echo json_encode(["runtimeError"=>$e->getMessage()]);}'
        . 'echo "|NODES=".json_encode(AdminMemoryFiles::$nodes);';
    [$exit, $out, $err] = subprocess($code);
    check($exit === 0 && $err === '', 'Telegram bridge native execution: ' . $err);
    return [json_decode(explode('|NODES=', $out)[0], true), json_decode(explode('|NODES=', $out)[1], true)];
};
$telegramBase = $readyNodes;
$telegramJob = json_decode($telegramBase[$jobPath.'/request.json']['data'],true);
$telegramJob['projectId'] = $aiProject;
$telegramBase[$jobPath.'/request.json']['data'] = json_encode($telegramJob);
$telegramBase['fixture://queue/music-maintenance'] = ['mode'=>0040700];
$telegramBase['fixture://queue/music-maintenance/.lock'] = ['mode'=>0100600,'data'=>''];
$snapshotPath = $jobPath . '/telegram-review/' . $prepIdentity['preparationId'] . '/snapshot.json';
$decisionPath = dirname($snapshotPath) . '/decision.json';
foreach ([[], array_merge($prepIdentity,['id'=>'../bad']), $prepIdentity+['selection'=>[]]] as $bad) {
    [$result,$same] = $runTelegramBridge($telegramBase,'telegram-snapshot',$bad);
    check($result === ['error'=>400] && $same === $telegramBase, 'invalid/missing/caller selection cannot mutate Telegram review');
}
foreach (['telegram-approve','telegram-reject'] as $command) {
    foreach ([null, 'ABC', str_repeat('A',64), [], str_repeat('a',63)] as $hash) {
        [$result,$same] = $runTelegramBridge($telegramBase,$command,$prepIdentity+['reviewHash'=>$hash]);
        check($result === ['error'=>400] && $same === $telegramBase, 'mutations require lowercase64 exact hash');
    }
}
[$result,$same] = $runTelegramBridge($telegramBase,'telegram-snapshot',array_merge($prepIdentity,['projectId'=>str_repeat('f',32)]));
check($result === ['error'=>404] && $same === $telegramBase, 'cross-project snapshot rejected without changes');
$foreign = $telegramBase;
$foreignJob = json_decode($foreign[$jobPath.'/request.json']['data'],true);
$foreignJob['owner'] = str_repeat('f',64);
$foreign[$jobPath.'/request.json']['data'] = json_encode($foreignJob);
[$result,$same] = $runTelegramBridge($foreign,'telegram-snapshot',$prepIdentity);
check($result === ['error'=>404] && $same === $foreign, 'foreign owner cannot snapshot');
[$snapshotReceipt,$snapshotNodes] = $runTelegramBridge($telegramBase,'telegram-snapshot',$prepIdentity);
check($snapshotReceipt['state'] === 'snapshot-ready', 'ready preparation produces private Telegram snapshot');
check(array_keys($snapshotReceipt) === ['state','projectId','id','title','preparationId','reviewHash']
    && preg_match('/\A[a-f0-9]{64}\z/D',$snapshotReceipt['reviewHash']), 'safe bounded receipt excludes captions, design, file paths');
$snapshot = json_decode($snapshotNodes[$snapshotPath]['data'],true);
check(count($snapshot) === 6 && $snapshot['version'] === 1 && $snapshot['selection']['candidateId'] === '1'
    && $snapshot['selection']['autoUploadYoutube'] === false && isset($snapshot['selection']['design'])
    && $snapshot['selection']['candidateOverrides'][0]['captionsRevision'] === 0,
    'snapshot freezes exact design, saved upload bool and authoritative revision-zero captions');
check(!isset($snapshotNodes[$jobPath.'/selection.json']) && !isset($snapshotNodes[$decisionPath])
    && !isset($snapshot['selection']['bodyPreviewRevision']), 'snapshot cannot allocate final render/body preview/upload');
check($snapshotNodes[$aiPath.'/usage.json'] === $telegramBase[$aiPath.'/usage.json']
    && $snapshotNodes[$aiPath.'/draft.json'] === $telegramBase[$aiPath.'/draft.json'], 'snapshot consumes no quota and changes no saved project');
check(($snapshotNodes[$snapshotPath]['mode'] & 0777) === 0600
    && ($snapshotNodes[dirname($snapshotPath)]['mode'] & 0777) === 0700, 'snapshot is site-private');
[$duplicate,$same] = $runTelegramBridge($snapshotNodes,'telegram-snapshot',$prepIdentity);
check($duplicate === $snapshotReceipt && $same === $snapshotNodes, 'duplicate snapshot immutable and byte-stable');
$approval = $prepIdentity+['reviewHash'=>$snapshotReceipt['reviewHash']];
[$result,$same] = $runTelegramBridge($snapshotNodes,'telegram-approve',array_merge($approval,['reviewHash'=>str_repeat('0',64)]));
check($result['state'] === 'stale' && $same === $snapshotNodes, 'wrong hash cannot mutate quota or production');
[$result,$same] = $runTelegramBridge($telegramBase,'telegram-approve',$approval);
check($result['state'] === 'stale' && $same === $telegramBase, 'approve without existing viewed snapshot is inert');
// View-only navigation may increase projectRevision, but never changes immutable content hash.
[$out,$navigated,$response] = $runLifecycle($snapshotNodes,$navigationPost,true,'full',$aiSession);
[$result,$same] = $runTelegramBridge($navigated,'telegram-snapshot',$prepIdentity);
check($result === $snapshotReceipt && $same === $navigated, 'view-only navigation preserves Telegram snapshot');
foreach (['title','volume','music','captions','cancel','delete','project-delete','preparation','corrupt','final-mismatch'] as $case) {
    $nodes = $snapshotNodes;
    $saved = $readyDraft;
    if ($case === 'title') $saved['title'] = '영상 이후 바뀐 제목';
    elseif ($case === 'volume') $saved['selection']['musicVolume'] = 0.5;
    elseif ($case === 'music') $saved['selection']['musicId'] = 'missing-track';
    elseif ($case === 'captions') {
        $nodes[$jobPath.'/candidate-captions'] = ['mode'=>0040700];
        $nodes[$jobPath.'/candidate-captions/1.json'] = ['mode'=>0100600,'data'=>json_encode([
            'candidateId'=>'1','captionsRevision'=>1,'captions'=>[['start'=>0,'end'=>1,'text'=>'영상 이후 수정된 자막']]])];
    } elseif ($case === 'cancel') $nodes[$jobPath.'/cancel.json'] = ['mode'=>0100600,'data'=>'{}'];
    elseif ($case === 'delete') $nodes[$jobPath.'/delete-request.json'] = ['mode'=>0100600,'data'=>'{}'];
    elseif ($case === 'project-delete') $nodes[$aiPath.'/delete.json'] = ['mode'=>0100600,'data'=>'{}'];
    elseif ($case === 'preparation') $saved['reviewPreparation']['state'] = 'canceled';
    elseif ($case === 'corrupt') $nodes[$snapshotPath]['data'] = '{';
    elseif ($case === 'final-mismatch') $nodes[$jobPath.'/selection.json'] = ['mode'=>0100600,'data'=>'{}'];
    if ($saved !== $readyDraft) $nodes[$aiPath.'/draft.json']['data'] = json_encode($saved);
    foreach (['telegram-snapshot','telegram-approve','telegram-reject'] as $command) {
        [$result,$same] = $runTelegramBridge($nodes,$command,$command === 'telegram-snapshot' ? $prepIdentity : $approval);
        check($result['state'] === 'stale' && $same === $nodes, $case . ' rejects stale review without spending/writes');
    }
}
[$rejected,$rejectedNodes] = $runTelegramBridge($snapshotNodes,'telegram-reject',$approval);
check($rejected['state'] === 'rejected' && !isset($rejectedNodes[$jobPath.'/selection.json'])
    && $rejectedNodes[$snapshotPath] === $snapshotNodes[$snapshotPath]
    && $rejectedNodes[$aiPath.'/draft.json'] === $snapshotNodes[$aiPath.'/draft.json'], 'reject immutable, no project edits/render');
foreach (['telegram-reject','telegram-approve','telegram-snapshot'] as $command) {
    [$result,$same] = $runTelegramBridge($rejectedNodes,$command,$command === 'telegram-snapshot' ? $prepIdentity : $approval);
    check($result === $rejected && $same === $rejectedNodes, 'rejected review cannot later approve or replace snapshot');
}
[$approved,$approvedNodes] = $runTelegramBridge($snapshotNodes,'telegram-approve',$approval);
$approvedDraft = json_decode($approvedNodes[$aiPath.'/draft.json']['data'],true);
check($approved['state'] === 'approved' && json_decode($approvedNodes[$jobPath.'/selection.json']['data'],true) === $snapshot['selection']
    && $approvedDraft['step'] === 4 && $approvedDraft['selection'] === $snapshot['selection'], 'only approve publishes exact snapshot and moves project to step4');
check($approvedNodes[$aiPath.'/usage.json'] === $snapshotNodes[$aiPath.'/usage.json']
    && $approvedNodes[$snapshotPath] === $snapshotNodes[$snapshotPath], 'approval does not consume AI quota or rewrite viewed snapshot');
foreach (['telegram-approve','telegram-reject','telegram-snapshot'] as $command) {
    [$result,$same] = $runTelegramBridge($approvedNodes,$command,$command === 'telegram-snapshot' ? $prepIdentity : $approval);
    check($result === $approved && $same === $approvedNodes, 'approved duplicate receipt cannot queue another render or reverse production');
}
// Crash after final publication, before decision: exact immutable selection is safely adopted, not republished.
$interrupted = $snapshotNodes;
$interrupted[$jobPath.'/selection.json'] = $approvedNodes[$jobPath.'/selection.json'];
[$result,$recovered] = $runTelegramBridge($interrupted,'telegram-approve',$approval);
check($result === $approved && $recovered[$jobPath.'/selection.json'] === $interrupted[$jobPath.'/selection.json']
    && json_decode($recovered[$aiPath.'/draft.json']['data'],true)['step'] === 4, 'interrupted approval resumes idempotently');
// Explicitly send current edits without another recommendation/design request.
$sendNodes = $telegramBase;
$capPath = 'fixture://queue/capabilities.json';
$sendCaps = json_decode($sendNodes[$capPath]['data'], true);
$sendCaps['telegramReviewConfigured'] = true;
$sendNodes[$capPath]['data'] = json_encode($sendCaps);
$sendPost = ['action'=>'sendTelegramReview','csrf'=>'abc','projectId'=>$aiProject,
    'projectRevision'=>(string)$readyDraft['projectRevision'],'id'=>$jobId];
[$out,$sentNodes,$sent] = $runLifecycle($sendNodes,$sendPost,true,'full',$aiSession);
check(str_contains($out,'|STATUS=202') && $sent['draft']['reviewPreparation']['state'] === 'ready',
    'explicit send prepares current saved design without AI: '.explode('|NODES=',$out)[0]);
check($sentNodes[$aiPath.'/usage.json'] === $sendNodes[$aiPath.'/usage.json']
    && !isset($sentNodes[$jobPath.'/selection.json'])
    && $sent['draft']['endingTexts'] === $readyDraft['endingTexts'], 'send preserves design/quota and cannot render final');
[$out,$same,$again] = $runLifecycle($sentNodes,$sendPost,true,'full',$aiSession);
check(str_contains($out,'|STATUS=200') && $again['reused'] && $same === $sentNodes, 'duplicate send reuses one preparation');
foreach ([['csrf'=>'wrong'],['id'=>str_repeat('f',32)],['projectRevision'=>'999']] as $bad) {
    [$out,$same] = $runLifecycle($sendNodes,array_merge($sendPost,$bad),true,'full',$aiSession);
    check(preg_match('/\|STATUS=(403|404|409)/',$out) && $same === $sendNodes, 'invalid send cannot mutate');
}
[$out,$same] = $runLifecycle($telegramBase,$sendPost,true,'full',$aiSession);
check(str_contains($out,'|STATUS=503') && $same === $telegramBase, 'missing Telegram capability fails closed');
$bridgeSource = $sources['_review_bridge.php'];
// Execute the CLI field gate too: library-only tests miss wrapper rejections.
$gateStart = strpos($bridgeSource, '        $allowed =');
$gateEnd = strpos($bridgeSource, "\n    }\n    \$settings", $gateStart);
check($gateStart !== false && $gateEnd !== false, 'CLI input field gate located');
$gate = substr($bridgeSource, $gateStart, $gateEnd - $gateStart);
foreach ([
    ['telegram-music-change', ['musicId'=>'cc0-test','requestId'=>str_repeat('a',32),'expiresAt'=>1], true],
    ['telegram-music-change', ['musicId'=>'cc0-test','excludeMusicId'=>'cc0-old','requestId'=>str_repeat('a',32),'expiresAt'=>1], true],
    ['telegram-music-change', ['unexpected'=>true], false],
    ['telegram-approve', ['excludeMusicId'=>'cc0-old'], false],
] as [$command,$extra,$accepted]) {
    $input = array_merge(['projectId'=>str_repeat('b',32),'id'=>str_repeat('c',32),
        'preparationId'=>str_repeat('d',32),'reviewHash'=>str_repeat('e',64)],$extra);
    [$gateExit,$gateOut] = subprocess('<?php $command=' . var_export($command,true)
        . ';$input=' . var_export($input,true) . ';try {' . $gate
        . ';echo "accepted";}catch(Throwable $e){echo "rejected";}');
    check($gateExit === 0 && $gateOut === ($accepted ? 'accepted' : 'rejected'),
        'CLI wrapper permits optional exclusion only for music change and rejects unknown fields');
}
check(str_contains($bridgeSource,"PHP_SAPI !== 'cli'") && str_contains($bridgeSource,"posix_geteuid()")
    && str_contains($bridgeSource,'shorts-telegram-lib.php'), 'Telegram commands retain CLI/site-account authentication and fixed library bootstrap');
echo "PASS Telegram: private immutable snapshots, authoritative captions/design, CLI owner/auth, cross-project/hash guards, view navigation, stale edit/music/captions/delete/cancel, reject, exact approve boundary, duplicate/crash recovery, zero AI spend\n";

// The real helper validates music locally and never grants approval while changing it.
[$listed,$same] = $runTelegramBridge($snapshotNodes,'telegram-music-list',$approval);
check($listed['state'] === 'snapshot-ready' && is_array($listed['tracks']) && $same === $snapshotNodes,
    'music listing is guarded and read-only');
$changeInput = $approval + ['musicId'=>'none','requestId'=>str_repeat('c',32),'expiresAt'=>time()+3600];
foreach ([['musicId'=>'missing-track'],['expiresAt'=>time()-1],['reviewHash'=>str_repeat('0',64)]] as $bad) {
    [$result,$same] = $runTelegramBridge($snapshotNodes,'telegram-music-change',array_merge($changeInput,$bad));
    check($result['state'] === 'stale' && $result['replacement'] === null && $same === $snapshotNodes,
        'invalid asset/expired/stale music cannot mutate');
}
foreach ([['requestId'=>'../bad'],['expiresAt'=>'123'],['musicId'=>null]] as $bad) {
    [$result,$same] = $runTelegramBridge($snapshotNodes,'telegram-music-change',array_merge($changeInput,$bad));
    check($result === ['error'=>400] && $same === $snapshotNodes,'invalid music mutation rejected');
}
[$changed,$changedNodes] = $runTelegramBridge($snapshotNodes,'telegram-music-change',$changeInput);
check($changed['state'] === 'music-changed' && $changed['replacement']['state'] === 'ready'
    && $changed['replacement']['preparationId'] !== $prepIdentity['preparationId'], 'music creates fresh ready review');
$changedDraft = json_decode($changedNodes[$aiPath.'/draft.json']['data'],true);
check($changedDraft['selection']['musicId'] === 'none' && $changedDraft['selection']['musicStartSeconds'] === 0
    && !isset($changedNodes[$jobPath.'/selection.json'])
    && $changedNodes[$aiPath.'/usage.json'] === $snapshotNodes[$aiPath.'/usage.json'], 'music change never finalizes/spends AI');
[$again,$same] = $runTelegramBridge($changedNodes,'telegram-music-change',$changeInput);
check($again === $changed && $same === $changedNodes,'music retry replays exact durable receipt');
[$again,$same] = $runTelegramBridge($changedNodes,'telegram-approve',$approval);
check($again['state'] === 'stale' && $same === $changedNodes,'old approval invalidated');
[$again,$same] = $runTelegramBridge($changedNodes,'telegram-music-change',array_merge($changeInput,['musicId'=>'other']));
check($again['state'] === 'stale' && $same === $changedNodes,'same key different payload rejected');
$intentPath = dirname($snapshotPath).'/music-change.json';
$intent = json_decode($changedNodes[$intentPath]['data'],true);
$intent['state']='pending';
$crash = $snapshotNodes;
$crash[$intentPath] = ['mode'=>0100600,'data'=>json_encode($intent)];
[$again,$recovered] = $runTelegramBridge($crash,'telegram-music-change',$changeInput);
check($again === $changed && json_decode($recovered[$aiPath.'/draft.json']['data'],true) === $changedDraft,
    'music write-ahead recovery preserves replacement identity');
$newIdentity = array_intersect_key($changed['replacement'],array_flip(['projectId','id','preparationId']));
[$newSnapshot,$newNodes] = $runTelegramBridge($changedNodes,'telegram-snapshot',$newIdentity);
check($newSnapshot['state'] === 'snapshot-ready' && !isset($newNodes[$jobPath.'/selection.json']),
    'replacement requires new snapshot and approval');
echo "PASS Telegram music: guarded list/change, invalid/expired inputs, new approval, no paid work, replay and crash recovery\n";

// Verified audio fixtures exercise the automatic list and future-only exclusion.
$audioNodes = $snapshotNodes;
$audioNodes['fixture://music'] = ['mode'=>0040700];
check(shorts_music_suitability(['id'=>'cc0-jb-track', 'description'=>'Gentle hopeful piano, singing-bowl']) !== null,
    'instrument singing bowl is not a vocal');
check(shorts_music_suitability(['id'=>'cc0-jb-track', 'description'=>'Calming piano, singing bowl']) !== null,
    'calming instrumental metadata remains eligible');
check(shorts_music_suitability(['id'=>'cc0-jb-track', 'description'=>'Gentle piano, singing']) === null,
    'actual singing still excluded');
$audioTracks = []; $verified = [];
foreach (['cc0-old'=>'Warm gentle piano', 'cc0-jb-new'=>'Modern hopeful ambient piano',
    'cc0-sad'=>'Warm piano but sad', 'cc0-fast'=>'Warm piano 140 bpm',
    'cc0-unverified'=>'Warm peaceful piano'] as $id => $description) {
    $track = ['id'=>$id, 'label'=>$id, 'description'=>$description, 'license'=>'CC0-1.0',
        'attributionRequired'=>false, 'licenseUrl'=>'https://creativecommons.org/publicdomain/zero/1.0/',
        'file'=>$id.'.mp3', 'sha256'=>str_repeat('a',64)];
    $audioTracks[] = $track;
    $audioNodes['fixture://music/'.$id.'.mp3'] = ['mode'=>0100600,'data'=>'audio-'.$id];
    if ($id !== 'cc0-unverified') $verified[$id] = ['fileSha256'=>$track['sha256'],'durationSeconds'=>30];
}
$audioNodes['fixture://music/metadata.json'] = ['mode'=>0100600,'data'=>json_encode(['tracks'=>$audioTracks])];
$audioNodes['fixture://music/decode-report.json'] = ['mode'=>0100600,'data'=>json_encode(['verified'=>$verified])];
$cap = json_decode($audioNodes['fixture://queue/capabilities.json']['data'],true);
$cap['music'] = $audioTracks;
$audioNodes['fixture://queue/capabilities.json']['data'] = json_encode($cap);
[$list,$same] = $runTelegramBridge($audioNodes,'telegram-music-list',$approval);
check(array_keys($list) === ['state','projectId','id','title','preparationId','reviewHash','tracks','musicId']
    && array_column($list['tracks'],'id') === ['cc0-jb-new','cc0-old'] && $same === $audioNodes,
    'list keeps compatible fields and deterministically ranks only suitable decode-verified tracks');
$installOld = array_merge($changeInput,['musicId'=>'cc0-old']);
[$installed,$oldNodes] = $runTelegramBridge($audioNodes,'telegram-music-change',$installOld);
$oldIdentity = array_intersect_key($installed['replacement'],array_flip(['projectId','id','preparationId']));
[$oldReceipt,$oldNodes] = $runTelegramBridge($oldNodes,'telegram-snapshot',$oldIdentity);
$oldApproval = $oldIdentity + ['reviewHash'=>$oldReceipt['reviewHash']];
$excludeInput = $oldApproval + ['musicId'=>'cc0-jb-new','excludeMusicId'=>'cc0-old',
    'requestId'=>str_repeat('d',32),'expiresAt'=>time()+3600];
$ledgerPath = 'fixture://queue/music-maintenance/excluded.json';
$oldSnapshotPath = $jobPath.'/telegram-review/'.$oldIdentity['preparationId'].'/snapshot.json';
$excludeIntentPath = dirname($oldSnapshotPath).'/music-change.json';
foreach ([null, '', [], 'none', '../bad', 'cc0-jb-new', 'cc0-'.str_repeat('a',97)] as $bad) {
    [$result,$same] = $runTelegramBridge($oldNodes,'telegram-music-change',array_merge($excludeInput,['excludeMusicId'=>$bad]));
    check($result === ['error'=>400] && $same === $oldNodes, 'invalid exclusion rejected without mutation');
}
foreach ([['excludeMusicId'=>'cc0-sad'], ['musicId'=>'cc0-unverified'], ['musicId'=>'cc0-missing'],
    ['expiresAt'=>time()-1], ['reviewHash'=>str_repeat('0',64)]] as $bad) {
    [$result,$same] = $runTelegramBridge($oldNodes,'telegram-music-change',array_merge($excludeInput,$bad));
    check($result['state'] === 'stale' && $same === $oldNodes, 'mismatched/stale/no eligible replacement never excludes current');
}
foreach ([['version'=>1,'excluded'=>['cc0-jb-new']], ['version'=>2,'excluded'=>[]],
    ['version'=>1,'excluded'=>['cc0-old','cc0-old']], ['version'=>1,'excluded'=>['../bad']],
    ['version'=>1,'excluded'=>['cc0-old'=>[]]], ['version'=>1,'excluded'=>new stdClass()],
    ['version'=>1,'excluded'=>['none']], ['version'=>1,'excluded'=>['not-catalog-id']],
    ['version'=>1,'excluded'=>['cc0-'.str_repeat('a',97)]],
    ['version'=>1,'excluded'=>['cc0-old','cc0-jb-new']]] as $ledger) {
    $blocked = $oldNodes;
    $blocked[$ledgerPath] = ['mode'=>0100600,'data'=>json_encode($ledger)];
    [$result,$same] = $runTelegramBridge($blocked,'telegram-music-change',$excludeInput);
    check($result['state'] === 'stale' && $same === $blocked, 'excluded replacement/invalid ledger fails closed');
}
foreach (['empty','prior','long-valid','ledger-link','parent-link'] as $scenario) {
    $fixture = $oldNodes;
    $prior = $scenario === 'long-valid' ? ['cc0-'.str_repeat('z',96)] : ['cc0-sad'];
    $fixture[$ledgerPath] = ['mode'=>0100600,
        'data'=>json_encode(['version'=>1,'excluded'=>$scenario === 'empty' ? [] : $prior])];
    if ($scenario === 'ledger-link') $fixture[$ledgerPath]['mode'] = 0120777;
    if ($scenario === 'parent-link') $fixture['fixture://queue/music-maintenance'] = ['mode'=>0120777];
    [$result,$after] = $runTelegramBridge($fixture,'telegram-music-change',$excludeInput);
    if (str_contains($scenario,'link')) {
        check(($scenario === 'parent-link' ? ($result['runtimeError'] ?? '') === 'telegram guards'
                : ($result['state'] ?? '') === 'stale') && $after === $fixture,
                'unsafe ledger path fails closed '.$scenario);
    } else {
        $expected = array_merge($scenario === 'empty' ? [] : $prior,['cc0-old']); sort($expected,SORT_STRING);
        check($result['state'] === 'music-changed'
            && json_decode($after[$ledgerPath]['data'],true)['excluded'] === $expected,
            'empty/global prior exclusions and max100 IDs preserved '.$scenario);
    }
}
[$excludedReceipt,$excludedNodes] = $runTelegramBridge($oldNodes,'telegram-music-change',$excludeInput);
check($excludedReceipt['state'] === 'music-changed'
    && json_decode($excludedNodes[$ledgerPath]['data'],true) === ['version'=>1,'excluded'=>['cc0-old']],
    'normal exclusion and replacement commit together');
check($excludedNodes[$oldSnapshotPath] === $oldNodes[$oldSnapshotPath]
    && $excludedNodes['fixture://music/cc0-old.mp3'] === $oldNodes['fixture://music/cc0-old.mp3']
    && !isset($excludedNodes[$jobPath.'/selection.json'])
    && $excludedNodes[$aiPath.'/usage.json'] === $oldNodes[$aiPath.'/usage.json'],
    'exclude never unlinks referenced media, mutates historical snapshot, approves, or spends AI');
[$replay,$same] = $runTelegramBridge($excludedNodes,'telegram-music-change',$excludeInput);
check($replay === $excludedReceipt && $same === $excludedNodes, 'exclusion replay is byte-stable with one replacement');
[$replay,$same] = $runTelegramBridge($excludedNodes,'telegram-music-change',array_diff_key($excludeInput,['excludeMusicId'=>true]));
check($replay['state'] === 'stale' && $same === $excludedNodes, 'same request without exclusion cannot replay different payload');
$pending = json_decode($excludedNodes[$excludeIntentPath]['data'],true); $pending['state'] = 'pending';
foreach ([0,1,2,3] as $boundary) {
    $interrupted = $oldNodes;
    $interrupted[$excludeIntentPath] = ['mode'=>0100600,'data'=>json_encode($pending)];
    if ($boundary >= 1) $interrupted[$aiPath.'/draft.json'] = $excludedNodes[$aiPath.'/draft.json'];
    if ($boundary >= 2) $interrupted[$ledgerPath] = $excludedNodes[$ledgerPath];
    if ($boundary >= 3) $interrupted[$jobPath.'/telegram-review-request.json'] = $excludedNodes[$jobPath.'/telegram-review-request.json'];
    [$recovered,$recoveredNodes] = $runTelegramBridge($interrupted,'telegram-music-change',$excludeInput);
    check($recovered === $excludedReceipt
        && $recoveredNodes[$aiPath.'/draft.json'] === $excludedNodes[$aiPath.'/draft.json']
        && $recoveredNodes[$ledgerPath] === $excludedNodes[$ledgerPath], 'interrupted exclusion write recovers boundary '.$boundary);
    [$replayed,$same] = $runTelegramBridge($recoveredNodes,'telegram-music-change',$excludeInput);
    check($replayed === $excludedReceipt && $same === $recoveredNodes, 'recovered exclusion replay idempotent '.$boundary);
}
// Exclusion by another review must not invalidate a saved track/approval.
$historic = $oldNodes;
$historic[$ledgerPath] = $excludedNodes[$ledgerPath];
$cap['music'] = array_values(array_filter($audioTracks,fn($track)=>$track['id'] !== 'cc0-old'));
$historic['fixture://queue/capabilities.json']['data'] = json_encode($cap);
[$historicList,$same] = $runTelegramBridge($historic,'telegram-music-list',$oldApproval);
check($historicList['state'] === 'snapshot-ready' && $historicList['musicId'] === 'cc0-old'
    && array_column($historicList['tracks'],'id') === ['cc0-jb-new'], 'excluded current remains saved but absent from future lists');
[$historicApproval,$historicApproved] = $runTelegramBridge($historic,'telegram-approve',$oldApproval);
check($historicApproval['state'] === 'approved'
    && json_decode($historicApproved[$jobPath.'/selection.json']['data'],true)['musicId'] === 'cc0-old',
    'saved immutable review approval boundary survives global exclusion');
// Generated tracks use the same explicit change/exclusion and immutable approval boundary.
$generatedRevision = str_repeat('e',32); $generatedId = 'ai-lyria-'.$generatedRevision;
$receipt = 'AI generated receipt; not CC0'; $generatedAudio = 'generated-audio';
$generatedTrack = ['id'=>$generatedId,'label'=>'AI warm piano','description'=>'Bright warm modern instrumental piano',
    'file'=>$generatedId.'.wav','sha256'=>hash('sha256',$generatedAudio),
    'license'=>'LicenseRef-Google-Lyria','licenseUrl'=>'https://ai.google.dev/gemini-api/terms','attributionRequired'=>false,
    'licenseEvidence'=>$generatedId.'.license.html','licenseEvidenceSha256'=>hash('sha256',$receipt),
    'provenance'=>['type'=>'ai-generated','provider'=>'openrouter','model'=>'google/lyria-3-pro-preview',
        'revision'=>$generatedRevision,'promptSha256'=>str_repeat('f',64),
        'termsUrls'=>['https://openrouter.ai/terms','https://ai.google.dev/gemini-api/terms']]];
$generatedNodes = $audioNodes;
$generatedNodes['fixture://music/'.$generatedId.'.wav'] = ['mode'=>0100600,'data'=>$generatedAudio];
$generatedNodes['fixture://music/'.$generatedId.'.license.html'] = ['mode'=>0100600,'data'=>$receipt];
$generatedNodes['fixture://music/metadata.json']['data'] = json_encode(['tracks'=>array_merge($audioTracks,[$generatedTrack])]);
$generatedNodes['fixture://music/decode-report.json']['data'] = json_encode(['verified'=>$verified + [
    $generatedId=>['fileSha256'=>$generatedTrack['sha256'],'durationSeconds'=>90]]]);
$cap['music'][] = $generatedTrack;
$generatedNodes['fixture://queue/capabilities.json']['data'] = json_encode($cap);
[$list,$same] = $runTelegramBridge($generatedNodes,'telegram-music-list',$approval);
check(in_array($generatedId,array_column($list['tracks'],'id'),true) && $same === $generatedNodes,
    'verified generated track participates in suitable library without mutating saved project');
[$installed,$generatedNodes] = $runTelegramBridge($generatedNodes,'telegram-music-change',array_merge($changeInput,['musicId'=>$generatedId]));
check($installed['state'] === 'music-changed','explicit generated music selection works through existing review flow');
$generatedIdentity = array_intersect_key($installed['replacement'],array_flip(['projectId','id','preparationId']));
[$generatedReceipt,$generatedNodes] = $runTelegramBridge($generatedNodes,'telegram-snapshot',$generatedIdentity);
$generatedApproval = $generatedIdentity + ['reviewHash'=>$generatedReceipt['reviewHash']];
$generatedSnapshotPath = $jobPath.'/telegram-review/'.$generatedIdentity['preparationId'].'/snapshot.json';
[$excluded,$excludedGenerated] = $runTelegramBridge($generatedNodes,'telegram-music-change',$generatedApproval + [
    'musicId'=>'cc0-jb-new','excludeMusicId'=>$generatedId,'requestId'=>str_repeat('f',32),'expiresAt'=>time()+3600]);
check($excluded['state'] === 'music-changed'
    && json_decode($excludedGenerated[$ledgerPath]['data'],true)['excluded'] === [$generatedId]
    && $excludedGenerated[$generatedSnapshotPath] === $generatedNodes[$generatedSnapshotPath]
    && $excludedGenerated['fixture://music/'.$generatedId.'.wav'] === $generatedNodes['fixture://music/'.$generatedId.'.wav'],
    'generated exclusion records exact namespace, preserves immutable review and media');
$historicGenerated = $generatedNodes; $historicGenerated[$ledgerPath] = $excludedGenerated[$ledgerPath];
[$approved,$approvedGenerated] = $runTelegramBridge($historicGenerated,'telegram-approve',$generatedApproval);
check($approved['state'] === 'approved'
    && json_decode($approvedGenerated[$jobPath.'/selection.json']['data'],true)['musicId'] === $generatedId,
    'historical generated selection remains approvable after future-only global exclusion');
echo "PASS Lyria Telegram: verified generated list/change, future-only exclusion, immutable saved selection/media/approval retained\n";
echo "PASS Telegram exclusion: suitable verified ranking, normal/missing/invalid/stale/no alternative, future-only ledger, immutable media/approval, replay and all four interrupted write boundaries\n";
